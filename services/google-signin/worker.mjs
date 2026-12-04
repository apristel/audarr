// Audarr's shared Google authorization service. Never logs request bodies or tokens.
// Deploy separately from user installations. Secrets belong in the hosting secret store.
export const SCOPE = 'https://www.googleapis.com/auth/youtube.readonly';

const HOME_HTML = "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Audarr \u2014 Google sign-in</title><style>body{max-width:760px;margin:64px auto;padding:24px;background:#0f1114;color:#e9edf2;font:18px/1.7 system-ui}a{color:#2be09a}h1{font-size:42px}</style><h1>Audarr</h1><p>Audarr is a self-hosted music library manager. Its optional Google connection displays your music likes and playlists so you can browse and choose what to import.</p><h2>Connect from your Audarr server</h2><p>Open YouTube Music in Audarr and choose Connect with Google. Sign in on Google's page using the displayed code. Audarr requests read-only YouTube access; connecting never starts downloads.</p><p>This service handles authorization and token renewal. Your Audarr server retrieves your library directly from Google. Google passwords are entered only on Google.</p><p><a href=\"/privacy.html\">Privacy policy</a> \u00b7 <a href=\"https://apristel.github.io/audarr/\">Audarr website and installation</a> \u00b7 <a href=\"https://github.com/apristel/audarr\">Source code</a></p><p>Support: <a href=\"mailto:adampristel@gmail.com\">adampristel@gmail.com</a></p></html>";
const PRIVACY_HTML = "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n<title>Audarr privacy policy</title><meta name=\"description\" content=\"How Audarr handles your Google connection and music library.\">\n<link rel=\"icon\" href=\"logo.svg\"><style>\n:root{color-scheme:dark}body{margin:0;background:#0f1114;color:#e9edf2;font:17px/1.75 system-ui,sans-serif}main{max-width:780px;margin:auto;padding:40px 24px 80px}a{color:#2be09a}h1,h2{line-height:1.25}h1{font-size:38px;margin-top:36px}h2{font-size:23px;margin-top:34px}.muted{color:#9aa3b1}code{font-size:14px;overflow-wrap:anywhere}nav{display:flex;align-items:center;gap:12px}nav img{width:32px;height:32px}li{margin:8px 0}\n</style></head><body><main>\n<nav><img src=\"logo.svg\" alt=\"\"><a href=\"./\">Audarr</a></nav>\n<h1>Privacy policy</h1><p class=\"muted\">Effective December 4, 2026</p>\n<p>Audarr is a self-hosted music library manager maintained by <a href=\"https://github.com/apristel\">apristel</a>. Your Audarr server stores your library. Connecting Google is optional; library file imports work without a Google connection.</p>\n<h2>What connecting Google allows</h2>\n<p>Audarr requests <strong>read-only YouTube access</strong> to retrieve music-category likes, playlists you own, and their video metadata. Google does not offer a permission limited to YouTube Music likes and playlists, so its consent page describes account-wide YouTube read access. This permission cannot change videos, playlists or ratings, or post comments. Your Google password is entered only on Google's pages.</p>\n<p>Google's API may omit playlists saved from other creators and some music details. Reading or importing this information does not start music downloads.</p>\n<h2>How shared sign-in works</h2>\n<p>Audarr's shared sign-in service, hosted on Cloudflare for the project, handles device authorization and token renewal with Google. During these requests, the service temporarily processes authorization codes and access credentials. It encrypts Google's refresh credential into an opaque connection credential returned to your Audarr server. The service's encryption key and Google app secret stay in the hosting secret store.</p>\n<p>The sign-in service does not fetch your playlists, likes, music files, or Google password, and does not keep a database of user credentials. Your Audarr server fetches library metadata directly from Google. Credentials travel over HTTPS; they are not placed in URLs or application logs. Hosting providers may process network information such as IP addresses and request timing for delivery and abuse prevention; see <a href=\"https://www.cloudflare.com/privacypolicy/\">Cloudflare's privacy policy</a>.</p>\n<p>If a server owner chooses a custom Google app under Advanced, authorization and renewal go directly from that Audarr server to Google instead of using the shared sign-in service.</p>\n<h2>What your Audarr server stores</h2>\n<p>Your server stores the connection credential, access token, and imported metadata such as track titles, artists, video IDs, playlist names, and available album details. Server administrators can access that server's data. Protect your server and configuration folder accordingly. Normal Audarr backups contain imported library metadata but exclude Google sign-in files.</p>\n<p>Imported metadata remains until you remove its collection or delete the server's configuration data. The shared service keeps authorization data only while processing a request; its encrypted connection credentials expire after one year unless renewed earlier. Google may invalidate a connection sooner.</p>\n<h2>Your controls</h2>\n<ul><li><strong>Log out of YouTube Music</strong> removes the connection credential from your Audarr server. Imported collections remain available until you remove them.</li>\n<li>Use <strong>Remove playlist</strong> in Audarr to delete an imported collection from that server. This does not delete the playlist at Google.</li>\n<li>Revoke Audarr's access at any time in <a href=\"https://myaccount.google.com/connections\">Google Account connections</a>.</li>\n<li>For deletion from an Audarr instance someone else operates, contact that server's administrator. Project maintainers cannot delete data on independently operated servers.</li></ul>\n<h2>Use and sharing</h2>\n<p>Audarr uses Google data to display your library, support the song choices you make, and find artists from saved playlists in Discover. The project does not sell Google user data, use it for advertising, or use it to train general-purpose AI models. Google connection data is shared only as needed with Google and the hosting provider to operate the connection, as described above.</p>\n<p>When you browse Discover, your Audarr server requests related artists from ListenBrainz using MusicBrainz artist IDs from your library or the inspirations you choose. Saved playlist artists can influence which library artists are used as inspirations. Artist names are used with Audarr's existing MusicBrainz lookup and Deezer photo integration to identify artists and display pictures. Google credentials, playlist names, song lists, and music files are not sent to ListenBrainz. Discover works without connecting Google; recommendations never add artists or download music automatically.</p>\n<p>Audarr's use and transfer of information received from Google APIs will adhere to the <a href=\"https://developers.google.com/terms/api-services-user-data-policy\">Google API Services User Data Policy</a>, including its Limited Use requirements.</p>\n<h2>Optional buddy sharing</h2>\n<p>You may set a profile avatar for your Audarr instance. The image is cropped and reduced to a small JPEG with uploaded metadata removed, then shared only with approved buddies over their encrypted connection. Changing or removing it updates connected buddies; previously viewed images may remain in their backups. Profile images are stored in the local database and included in normal backups. The optional Home Assistant integration can display these images and buddy connection status on your authenticated dashboards.</p>\n<p>Audarr Buddies is off by default. When enabled, you may invite another instance and choose to share your entire music library or selected artists. The approved buddy can browse the corresponding artist, album and track details, see cached artwork, and manually copy available music files. This does not share your Google credentials, imported YouTube likes or saved playlists. Removing a connection stops further access; music already copied to another server remains under that server owner's control.</p>\n<p>Both instances connect outward to a relay hosted on Cloudflare. Library details and music are encrypted between the instances; the relay has no content-decryption key. It stores connection capability hashes, expiry and revocation metadata, not music or catalogues. Inactive room metadata expires after 30 days. The hosting provider processes network information such as IP addresses, timing and traffic volumes. Buddy keys and credentials stay in the local Audarr database and are included in configuration backups; keep those backups private. You can disable Buddies, narrow sharing, or remove an individual buddy at any time.</p>\n<h2>Contact and changes</h2>\n<p>Questions about this integration or policy: <a href=\"mailto:adampristel@gmail.com\">adampristel@gmail.com</a>. Policy changes will be published on this page with an updated effective date. Material changes to data handling will also be described in Audarr's release notes.</p>\n<p><a href=\"./\">Audarr website</a> \u00b7 <a href=\"https://github.com/apristel/audarr\">Source code</a></p>\n</main></body></html>\n";
function publicPage(content) { return new Response(content,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'public, max-age=300','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'",'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}}); }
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
  const response = await fetcher(url,{method:'POST',body:new URLSearchParams(values),redirect:'manual',signal:AbortSignal.timeout(20000)});
  if ((response.status >= 300 && response.status < 400) || response.status >= 500 || response.status === 429) throw new Error('upstream unavailable');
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
  if (request.method === 'GET' && url.pathname === '/') return publicPage(HOME_HTML);
  if (request.method === 'GET' && url.pathname === '/privacy.html') return publicPage(PRIVACY_HTML);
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
