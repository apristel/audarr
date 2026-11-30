// Audarr's shared Google authorization service. Never logs request bodies or tokens.
// Deploy separately from user installations. Secrets belong in the hosting secret store.
export const SCOPE = 'https://www.googleapis.com/auth/youtube.readonly';
const encoder = new TextEncoder();
const decoder = new TextDecoder();
const GOOGLE_CODE = 'https://oauth2.googleapis.com/device/code';
const GOOGLE_TOKEN = 'https://oauth2.googleapis.com/token';
const allowedErrors = new Set(['authorization_pending', 'slow_down', 'access_denied', 'expired_token', 'invalid_grant']);

function json(value, status = 200) {
  return Response.json(value, {status, headers: {'Cache-Control':'no-store', 'Pragma':'no-cache',
    'X-Content-Type-Options':'nosniff', 'Referrer-Policy':'no-referrer'}});
}
function encode(bytes) { return btoa(String.fromCharCode(...bytes)).replaceAll('+','-').replaceAll('/','_').replace(/=+$/,''); }
function decode(text) {
  if (!/^[\w-]+$/.test(text)) throw new Error('invalid envelope');
  return Uint8Array.from(atob(text.replaceAll('-','+').replaceAll('_','/')), c => c.charCodeAt(0));
}
async function key(env) {
  if (!/^[a-f\d]{64}$/i.test(env.AUDARR_AUTH_KEY || '')) throw new Error('missing signing key');
  const bytes = Uint8Array.from(env.AUDARR_AUTH_KEY.match(/../g), n => parseInt(n,16));
  return crypto.subtle.importKey('raw', bytes, 'AES-GCM', false, ['encrypt','decrypt']);
}
function context(env, purpose) { return encoder.encode('audarr-v1:' + purpose + ':' + env.GOOGLE_CLIENT_ID + ':' + SCOPE); }
export async function seal(env, purpose, value, seconds) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const data = encoder.encode(JSON.stringify({value, expires:Date.now() + seconds * 1000}));
  const encrypted = await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:context(env,purpose)},await key(env),data);
  return encode(iv) + '.' + encode(new Uint8Array(encrypted));
}
export async function unseal(env, purpose, envelope) {
  if (typeof envelope !== 'string' || envelope.length > 12000) throw new Error('invalid envelope');
  const parts = envelope.split('.');
  if (parts.length !== 2) throw new Error('invalid envelope');
  const plain = await crypto.subtle.decrypt({name:'AES-GCM',iv:decode(parts[0]),additionalData:context(env,purpose)},await key(env),decode(parts[1]));
  const data = JSON.parse(decoder.decode(plain));
  if (typeof data.value !== 'string' || !data.value || !Number.isFinite(data.expires) || data.expires <= Date.now()) throw new Error('expired envelope');
  return data.value;
}
async function body(request) {
  if (!request.headers.get('Content-Type')?.toLowerCase().startsWith('application/json')) throw new Error('JSON required');
  const reader = request.body?.getReader();
  let length = 0, chunks = [];
  if (!reader) throw new Error('missing body');
  while (true) {
    const {done,value} = await reader.read();
    if (done) break;
    length += value.byteLength;
    if (length > 16000) { await reader.cancel(); throw new Error('body too large'); }
    chunks.push(value);
  }
  const bytes = new Uint8Array(length); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk,offset); offset += chunk.length; }
  const data = JSON.parse(decoder.decode(bytes));
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('invalid body');
  return data;
}
async function fingerprint(value) {
  return encode(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode(value))));
}
async function google(url, values, fetcher) {
  const response = await fetcher(url,{method:'POST',body:new URLSearchParams(values),redirect:'error',signal:AbortSignal.timeout(20000)});
  if (response.status >= 500 || response.status === 429) throw new Error('upstream unavailable');
  const data = await response.json();
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('invalid upstream');
  if (data.error) return {error:allowedErrors.has(data.error) ? data.error : 'temporarily_unavailable'};
  if (!response.ok) throw new Error('upstream rejected');
  return data;
}
function readOnly(scope) { return typeof scope === 'string' && scope.trim() === SCOPE; }
export async function handle(request, env, fetcher = fetch) {
  const url = new URL(request.url);
  const ready = !!(env.GOOGLE_CLIENT_ID && env.GOOGLE_CLIENT_SECRET && /^[a-f\d]{64}$/i.test(env.AUDARR_AUTH_KEY || '') && env.START_LIMITER && env.TOKEN_LIMITER);
  if (request.method === 'GET' && url.pathname === '/health') return json({status:ready ? 'ready' : 'not_configured'},ready ? 200 : 503);
  if (request.method === 'GET' && url.pathname === '/') return new Response('Audarr Google sign-in service. Learn more: https://apristel.github.io/audarr/',{headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store'}});
  if (!['/v1/device/code','/v1/device/token','/v1/token/refresh'].includes(url.pathname)) return json({error:'not_found'},404);
  if (request.method !== 'POST') return json({error:'method_not_allowed'},405);
  if (url.protocol !== 'https:' || request.headers.has('Origin') || url.search) return json({error:'invalid_request'},400);
  if (!ready) return json({error:'temporarily_unavailable'},503);
  let data;
  try { data = await body(request); } catch { return json({error:'invalid_request'},400); }
  try {
    if (url.pathname === '/v1/device/code') {
      const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
      if (!(await env.START_LIMITER.limit({key:await fingerprint(ip)})).success) return json({error:'slow_down'},429);
      const result = await google(GOOGLE_CODE,{client_id:env.GOOGLE_CLIENT_ID,scope:SCOPE},fetcher);
      if (result.error) return json({error:'temporarily_unavailable'},503);
      const verificationUrl = result.verification_url || result.verification_uri;
      const target = new URL(verificationUrl);
      if (target.protocol !== 'https:' || !['google.com','www.google.com','accounts.google.com'].includes(target.hostname)
          || typeof result.device_code !== 'string' || !result.device_code || typeof result.user_code !== 'string'
          || !result.user_code || !(Number(result.expires_in) > 0)) throw new Error('invalid code');
      const seconds = Math.min(1800,Number(result.expires_in));
      return json({device_code:await seal(env,'device',result.device_code,seconds),user_code:result.user_code,
        verification_url:verificationUrl,expires_in:seconds,interval:Math.max(5,Number(result.interval) || 5)});
    }
    const refresh = url.pathname === '/v1/token/refresh';
    const envelope = refresh ? data.refresh_token : data.device_code;
    let value;
    try { value = await unseal(env,refresh ? 'refresh' : 'device',envelope); }
    catch { return json({error:'invalid_grant'},400); }
    if (!(await env.TOKEN_LIMITER.limit({key:await fingerprint(envelope)})).success) return json({error:'slow_down'},429);
    const params = {client_id:env.GOOGLE_CLIENT_ID,client_secret:env.GOOGLE_CLIENT_SECRET};
    Object.assign(params,refresh ? {grant_type:'refresh_token',refresh_token:value} :
      {grant_type:'urn:ietf:params:oauth:grant-type:device_code',device_code:value});
    const result = await google(GOOGLE_TOKEN,params,fetcher);
    if (result.error) return json(result,result.error === 'temporarily_unavailable' ? 503 : 400);
    if ((!refresh || Object.hasOwn(result,'scope')) && !readOnly(result.scope)) return json({error:'invalid_grant'},400);
    if (typeof result.access_token !== 'string' || !result.access_token || !Number.isFinite(result.expires_in)
        || result.expires_in <= 0 || result.token_type?.toLowerCase() !== 'bearer') throw new Error('invalid token');
    const refreshToken = result.refresh_token || (refresh ? value : null);
    if (typeof refreshToken !== 'string' || !refreshToken) throw new Error('missing refresh');
    return json({access_token:result.access_token,refresh_token:await seal(env,'refresh',refreshToken,365*86400),
      token_type:'Bearer',scope:SCOPE,expires_in:result.expires_in});
  } catch { return json({error:'temporarily_unavailable'},503); }
}
export default {fetch(request,env) { return handle(request,env); }};
