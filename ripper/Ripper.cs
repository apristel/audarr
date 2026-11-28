using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;

namespace AudarrRipper
{
    public static class Native
    {
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr sec, uint disp, uint flags, IntPtr tmpl);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool DeviceIoControl(SafeFileHandle h, uint code, byte[] inBuf, int inSize, byte[] outBuf, int outSize, out int returned, IntPtr ov);
    }

    public class Toc
    {
        public int First;
        public int Last;
        public List<int> Offsets = new List<int>();
        public int Leadout;
        public List<int> Data = new List<int>();
        public string Signature()
        {
            return First + "-" + Last + "-" + Leadout + "-" + string.Join(",", Offsets.ConvertAll(x => x.ToString()).ToArray());
        }
    }

    public class CdDrive
    {
        public readonly string Letter;
        public CdDrive(string letter) { Letter = letter.Substring(0, 1).ToUpper(); }

        SafeFileHandle Open()
        {
            SafeFileHandle h = Native.CreateFile("\\\\.\\" + Letter + ":", 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
            if (h.IsInvalid) throw new IOException("cannot open drive " + Letter + ": (error " + Marshal.GetLastWin32Error() + ")");
            return h;
        }

        public Toc ReadToc()
        {
            byte[] o = new byte[804];
            int got;
            using (SafeFileHandle h = Open())
            {
                if (!Native.DeviceIoControl(h, 0x24000, null, 0, o, o.Length, out got, IntPtr.Zero)) return null;   // IOCTL_CDROM_READ_TOC
            }
            Toc t = new Toc();
            t.First = o[2];
            t.Last = o[3];
            if (t.Last < t.First || t.First == 0) return null;
            int n = t.Last - t.First + 1;
            for (int i = 0; i <= n; i++)
            {
                int p = 4 + i * 8;
                int control = o[p + 1] & 0x0F;
                int lba = (o[p + 5] * 60 + o[p + 6]) * 75 + o[p + 7] - 150;
                if (i == n) { t.Leadout = lba; break; }
                t.Offsets.Add(lba);
                if ((control & 0x04) != 0) t.Data.Add(t.First + i);
            }
            return t;
        }

        public string[] Model()
        {
            byte[] q = new byte[12];          // STORAGE_PROPERTY_QUERY: StorageDeviceProperty, PropertyStandardQuery
            byte[] o = new byte[1024];
            int got;
            try
            {
                using (SafeFileHandle h = Open())
                {
                    if (!Native.DeviceIoControl(h, 0x2D1400, q, q.Length, o, o.Length, out got, IntPtr.Zero)) return new string[] { "", "" };
                }
            }
            catch (IOException) { return new string[] { "", "" }; }
            return new string[] { Str(o, BitConverter.ToInt32(o, 12)), Str(o, BitConverter.ToInt32(o, 16)) };
        }

        static string Str(byte[] b, int off)
        {
            if (off <= 0 || off >= b.Length) return "";
            int e = off;
            while (e < b.Length && b[e] != 0) e++;
            return Encoding.ASCII.GetString(b, off, e - off).Trim();
        }

        public void Eject()
        {
            int got;
            using (SafeFileHandle h = Open())
            {
                Native.DeviceIoControl(h, 0x2D4808, null, 0, null, 0, out got, IntPtr.Zero);   // IOCTL_STORAGE_EJECT_MEDIA
            }
        }

        // Read 'count' 2352-byte audio sectors from 'lba' (IOCTL_CDROM_RAW_READ, CDDA mode)
        public bool RawRead(SafeFileHandle h, int lba, int count, byte[] dst, int dstOff)
        {
            byte[] info = new byte[16];
            Array.Copy(BitConverter.GetBytes((long)lba * 2048), 0, info, 0, 8);
            Array.Copy(BitConverter.GetBytes(count), 0, info, 8, 4);
            Array.Copy(BitConverter.GetBytes(2), 0, info, 12, 4);
            byte[] buf = new byte[count * 2352];
            int got;
            if (!Native.DeviceIoControl(h, 0x2403E, info, 16, buf, buf.Length, out got, IntPtr.Zero)) return false;
            if (got < buf.Length) return false;
            Array.Copy(buf, 0, dst, dstOff, buf.Length);
            return true;
        }

        public SafeFileHandle OpenForRead() { return Open(); }
    }

    public class Agent
    {
        string server, token;
        JavaScriptSerializer json = new JavaScriptSerializer();
        public Agent(string server, string token)
        {
            this.server = server.TrimEnd('/');
            this.token = token;
            json.MaxJsonLength = int.MaxValue;
        }

        public const string Version = "0.9.4";

        static void Say(string s) { Console.WriteLine(DateTime.Now.ToString("HH:mm:ss") + "  " + s); }

        Dictionary<string, object> Call(string method, string path, object body)
        {
            HttpWebRequest r = (HttpWebRequest)WebRequest.Create(server + "/api/v1/rip/agent/" + path);
            r.Method = method;
            r.Headers["X-Rip-Token"] = token;
            r.Timeout = 30000;
            r.Proxy = null;
            if (body != null)
            {
                byte[] b = Encoding.UTF8.GetBytes(json.Serialize(body));
                r.ContentType = "application/json";
                r.ContentLength = b.Length;
                using (Stream s = r.GetRequestStream()) s.Write(b, 0, b.Length);
            }
            using (HttpWebResponse resp = (HttpWebResponse)r.GetResponse())
            using (StreamReader sr = new StreamReader(resp.GetResponseStream()))
            {
                return json.Deserialize<Dictionary<string, object>>(sr.ReadToEnd());
            }
        }

        void Upload(int job, int track, byte[] data, uint crc1, uint crc2, int errors)
        {
            string q = "track?job=" + job + "&track=" + track + "&crc1=" + crc1 + "&crc2=" + crc2 + "&errors=" + errors;
            for (int attempt = 1; ; attempt++)
            {
                try
                {
                    HttpWebRequest r = (HttpWebRequest)WebRequest.Create(server + "/api/v1/rip/agent/" + q);
                    r.Method = "POST";
                    r.Headers["X-Rip-Token"] = token;
                    r.ContentType = "application/octet-stream";
                    r.ContentLength = data.Length;
                    r.AllowWriteStreamBuffering = false;
                    r.Timeout = 600000;
                    r.ReadWriteTimeout = 600000;
                    r.Proxy = null;
                    using (Stream s = r.GetRequestStream()) s.Write(data, 0, data.Length);
                    using (HttpWebResponse resp = (HttpWebResponse)r.GetResponse()) { }
                    return;
                }
                catch (WebException)
                {
                    if (attempt >= 4) throw;
                    Say("  upload failed, retrying...");
                    Thread.Sleep(3000 * attempt);
                }
            }
        }

        static int Int(object o) { return Convert.ToInt32(o); }

        static List<object> Items(object o)
        {
            List<object> l = new List<object>();
            System.Collections.IEnumerable e = o as System.Collections.IEnumerable;
            if (e != null && !(o is string)) foreach (object x in e) l.Add(x);
            return l;
        }

        public void Run()
        {
            List<CdDrive> drives = new List<CdDrive>();
            List<object> info = new List<object>();
            foreach (DriveInfo d in DriveInfo.GetDrives())
            {
                if (d.DriveType != DriveType.CDRom) continue;
                CdDrive cd = new CdDrive(d.Name);
                string[] m = cd.Model();
                drives.Add(cd);
                Dictionary<string, object> di = new Dictionary<string, object>();
                di["letter"] = cd.Letter; di["vendor"] = m[0]; di["product"] = m[1];
                info.Add(di);
                Say("Found drive " + cd.Letter + ": " + m[0] + " " + m[1]);
            }
            if (drives.Count == 0) { Say("No CD/DVD drive found. Plug one in and run this again."); return; }
            Dictionary<string, object> hello = new Dictionary<string, object>();
            hello["hostname"] = Environment.MachineName;
            hello["version"] = Version;
            hello["drives"] = info;
            Dictionary<string, object> h = Call("POST", "hello", hello);
            Say("Connected to Audarr as \"" + h["name"] + "\". Insert a CD; pick the album in Audarr's Rip CD page.");
            Dictionary<string, string> last = new Dictionary<string, string>();
            int failures = 0;
            while (true)
            {
                try
                {
                    foreach (CdDrive cd in drives)
                    {
                        Toc t = null;
                        try { t = cd.ReadToc(); } catch (IOException) { t = null; }
                        string sig = t == null ? "" : t.Signature();
                        string prev;
                        if (!last.TryGetValue(cd.Letter, out prev) || prev != sig)
                        {
                            string[] m = cd.Model();
                            Dictionary<string, object> body = new Dictionary<string, object>();
                            body["drive"] = cd.Letter; body["vendor"] = m[0]; body["product"] = m[1];
                            if (t != null)
                            {
                                Dictionary<string, object> toc = new Dictionary<string, object>();
                                toc["first"] = t.First; toc["last"] = t.Last; toc["offsets"] = t.Offsets; toc["leadout"] = t.Leadout; toc["data"] = t.Data;
                                body["toc"] = toc;
                                Say("Disc in " + cd.Letter + ": " + (t.Last - t.First + 1) + " tracks, " + (t.Leadout / 75 / 60) + " min. Choose the album in Audarr.");
                            }
                            else body["toc"] = null;
                            Call("POST", "disc", body);
                            last[cd.Letter] = sig;
                        }
                    }
                    Dictionary<string, object> next = Call("GET", "next", null);
                    string action = (string)next["action"];
                    if (action == "rip") Rip(drives, next);
                    else if (action == "eject")
                    {
                        CdDrive cd = drives.Find(x => x.Letter == (string)next["drive"]);
                        if (cd != null) { try { cd.Eject(); Say("Ejected " + cd.Letter + ":"); } catch (Exception) { } }
                        last.Remove((string)next["drive"]);
                    }
                    failures = 0;
                }
                catch (WebException e)
                {
                    failures++;
                    HttpWebResponse resp = e.Response as HttpWebResponse;
                    if (resp != null && (int)resp.StatusCode == 401) throw new UnauthorizedAccessException("This ripping station was removed in Audarr.");
                    if (failures == 1 || failures % 30 == 0) Say("Cannot reach Audarr (" + e.Message + "), retrying...");
                }
                Thread.Sleep(2000);
            }
        }

        void Rip(List<CdDrive> drives, Dictionary<string, object> job)
        {
            int jobId = Int(job["job_id"]);
            int offset = Int(job["offset"]);
            CdDrive cd = drives.Find(x => x.Letter == (string)job["drive"]);
            Dictionary<string, object> toc = (Dictionary<string, object>)job["toc"];
            int first = Int(toc["first"]);
            object[] offs = Items(toc["offsets"]).ToArray();
            int leadout = Int(toc["leadout"]);
            List<object> tracks = Items(job["tracks"]);
            bool reread = job.ContainsKey("reread") && job["reread"] is bool && (bool)job["reread"];
            Say((reread ? "Re-reading " + tracks.Count + " track(s) that did not verify" : "Ripping " + tracks.Count + " track(s)") +
                " (drive read offset " + (offset >= 0 ? "+" : "") + offset + ")");
            try
            {
                foreach (object to in tracks)
                {
                    int tn = Int(to);
                    int idx = tn - first;
                    int startLba = Int(offs[idx]);
                    int endLba = idx + 1 < offs.Length ? Int(offs[idx + 1]) : leadout;
                    bool isFirst = idx == 0, isLast = idx == offs.Length - 1;
                    int errors;
                    if (reread) FlushCache(cd, startLba, leadout);
                    DateTime t0 = DateTime.Now;
                    byte[] pcm = ReadTrack(cd, jobId, tn, startLba, endLba, leadout, offset, out errors);
                    double secs = Math.Max(0.1, (DateTime.Now - t0).TotalSeconds);
                    uint c1, c2;
                    ArCrc(pcm, isFirst, isLast, out c1, out c2);
                    Say(string.Format("  track {0,2}: {1:0.0} MB in {2:0}s ({3:0.0}x){4}", tn, pcm.Length / 1048576.0, secs,
                        (endLba - startLba) / 75.0 / secs, errors > 0 ? "  READ ERRORS: " + errors + " sectors" : ""));
                    Upload(jobId, tn, pcm, c1, c2, errors);
                }
                Dictionary<string, object> d = new Dictionary<string, object>();
                d["job_id"] = jobId;
                Call("POST", "done", d);
                Say("Done. Audarr is verifying, encoding FLAC and importing the album.");
            }
            catch (Exception e)
            {
                Say("Rip failed: " + e.Message);
                Dictionary<string, object> d = new Dictionary<string, object>();
                d["job_id"] = jobId; d["error"] = e.Message;
                try { Call("POST", "done", d); } catch (Exception) { }
            }
        }

        // Drives cache recently read audio; a re-read straight away would just return the same (possibly bad) data.
        // Reading ~5 MB from the other end of the disc pushes the track out of the cache first.
        static void FlushCache(CdDrive cd, int nearLba, int leadout)
        {
            int from = nearLba > leadout / 2 ? 0 : Math.Max(0, leadout - 2600);
            int to = Math.Min(leadout, from + 2400);
            byte[] junk = new byte[16 * 2352];
            using (SafeFileHandle h = cd.OpenForRead())
            {
                for (int s = from; s < to; s += 16) cd.RawRead(h, s, Math.Min(16, to - s), junk, 0);
            }
        }

        byte[] ReadTrack(CdDrive cd, int jobId, int tn, int startLba, int endLba, int leadout, int offset, out int errors)
        {
            errors = 0;
            long startSample = (long)startLba * 588 + offset;
            long endSample = (long)endLba * 588 + offset;
            int s0 = (int)Math.Floor(startSample / 588.0);
            int s1 = (int)Math.Ceiling(endSample / 588.0);
            byte[] raw = new byte[(long)(s1 - s0) * 2352];
            const int chunk = 16;
            int lastPct = -1;
            DateTime t0 = DateTime.Now;
            using (SafeFileHandle h = cd.OpenForRead())
            {
                for (int s = s0; s < s1; s += chunk)
                {
                    int n = Math.Min(chunk, s1 - s);
                    int dst = (s - s0) * 2352;
                    int lo = Math.Max(s, 0), hi = Math.Min(s + n, leadout);   // outside the disc stays silence (no overread)
                    if (hi > lo)
                    {
                        int d2 = dst + (lo - s) * 2352;
                        bool ok = false;
                        for (int attempt = 0; attempt < 5 && !ok; attempt++) ok = cd.RawRead(h, lo, hi - lo, raw, d2);
                        if (!ok)
                        {
                            for (int x = lo; x < hi; x++)
                            {
                                bool one = false;
                                for (int attempt = 0; attempt < 5 && !one; attempt++) one = cd.RawRead(h, x, 1, raw, d2 + (x - lo) * 2352);
                                if (!one) errors++;
                            }
                        }
                    }
                    int pct = (int)(100L * (s - s0) / Math.Max(1, s1 - s0));
                    if (pct / 5 != lastPct / 5)
                    {
                        lastPct = pct;
                        double secs = Math.Max(0.1, (DateTime.Now - t0).TotalSeconds);
                        Dictionary<string, object> p = new Dictionary<string, object>();
                        p["job_id"] = jobId; p["track"] = tn; p["pct"] = pct;
                        p["speed"] = Math.Round((s - s0) / 75.0 / secs, 1);
                        try
                        {
                            Dictionary<string, object> r = Call("POST", "progress", p);
                            if (r.ContainsKey("cancel") && (bool)r["cancel"]) throw new Exception("cancelled in Audarr");
                        }
                        catch (WebException) { }
                    }
                }
            }
            int skip = (int)((startSample - (long)s0 * 588) * 4);
            byte[] pcm = new byte[(endSample - startSample) * 4];
            Array.Copy(raw, skip, pcm, 0, pcm.Length);
            return pcm;
        }

        // AccurateRip v1 and v2 checksums of one track (offset-corrected PCM)
        static void ArCrc(byte[] pcm, bool isFirst, bool isLast, out uint v1, out uint v2)
        {
            long n = pcm.Length / 4;
            long from = isFirst ? 2940 : 0;
            long to = isLast ? n - 2940 : n;
            uint c1 = 0, hi = 0, lo = 0;
            for (long i = 0; i < n; i++)
            {
                long mul = i + 1;
                if (mul < from || mul > to) continue;
                uint v = BitConverter.ToUInt32(pcm, (int)(i * 4));
                c1 += (uint)mul * v;
                ulong p = (ulong)v * (ulong)mul;
                hi += (uint)(p >> 32);
                lo += (uint)p;
            }
            v1 = c1;
            v2 = hi + lo;
        }
    }

    public static class Program
    {
        static string ConfigPath()
        {
            string d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Audarr");
            Directory.CreateDirectory(d);
            return Path.Combine(d, "ripper.json");
        }

        static Dictionary<string, object> Post(string url, Dictionary<string, object> body)
        {
            JavaScriptSerializer js = new JavaScriptSerializer();
            HttpWebRequest r = (HttpWebRequest)WebRequest.Create(url);
            r.Method = "POST"; r.ContentType = "application/json"; r.Timeout = 30000; r.Proxy = null;
            byte[] b = Encoding.UTF8.GetBytes(js.Serialize(body));
            r.ContentLength = b.Length;
            using (Stream s = r.GetRequestStream()) s.Write(b, 0, b.Length);
            try
            {
                using (HttpWebResponse resp = (HttpWebResponse)r.GetResponse())
                using (StreamReader sr = new StreamReader(resp.GetResponseStream()))
                    return js.Deserialize<Dictionary<string, object>>(sr.ReadToEnd());
            }
            catch (WebException e)
            {
                HttpWebResponse resp = e.Response as HttpWebResponse;
                if (resp == null) throw new Exception("cannot reach " + url + " (" + e.Message + ")");
                using (StreamReader sr = new StreamReader(resp.GetResponseStream()))
                {
                    string t = sr.ReadToEnd();
                    try { object m; if (js.Deserialize<Dictionary<string, object>>(t).TryGetValue("error", out m)) throw new Exception((string)m); }
                    catch (ArgumentException) { }
                    throw new Exception("HTTP " + (int)resp.StatusCode);
                }
            }
        }

        static string Ask(string q, string def)
        {
            Console.ForegroundColor = ConsoleColor.Cyan;
            Console.Write("  " + q + (string.IsNullOrEmpty(def) ? "" : " [" + def + "]") + ": ");
            Console.ResetColor();
            string a = (Console.ReadLine() ?? "").Trim();
            return a.Length == 0 ? def : a;
        }

        // Pair with Audarr: address + 6-digit code from the Rip CD page -> this station's key (saved for next time)
        static bool Pair(ref string server, ref string token, string presetServer, string presetCode)
        {
            Console.WriteLine();
            Console.WriteLine("  Pair this computer with Audarr: in Audarr open Rip CD > Add ripping station.");
            Console.WriteLine("  It shows the address and a 6-digit pairing code.");
            Console.WriteLine();
            for (int attempt = 0; attempt < 5; attempt++)
            {
                if (attempt > 0 && Console.IsInputRedirected) return false;
                string s = presetServer ?? Ask("Audarr address", server ?? "http://");
                string code = presetCode ?? Ask("Pairing code", "");
                presetServer = null; presetCode = null;
                if (string.IsNullOrEmpty(s) || string.IsNullOrEmpty(code)) continue;
                if (!s.StartsWith("http://") && !s.StartsWith("https://")) s = "http://" + s;
                s = s.TrimEnd('/');
                try
                {
                    Dictionary<string, object> body = new Dictionary<string, object>();
                    body["code"] = code;
                    Dictionary<string, object> r = Post(s + "/api/v1/rip/pair", body);
                    server = s; token = (string)r["token"];
                    Dictionary<string, object> cfg = new Dictionary<string, object>();
                    cfg["server"] = server; cfg["token"] = token;
                    File.WriteAllText(ConfigPath(), new JavaScriptSerializer().Serialize(cfg));
                    Console.ForegroundColor = ConsoleColor.Green;
                    Console.WriteLine("  Paired as \"" + r["name"] + "\".");
                    Console.ResetColor();
                    return true;
                }
                catch (Exception e)
                {
                    Console.ForegroundColor = ConsoleColor.Red;
                    Console.WriteLine("  " + e.Message);
                    Console.ResetColor();
                    server = s;
                }
            }
            return false;
        }

        public static int Main(string[] args)
        {
            try { Console.Title = "Audarr ripping station"; } catch (Exception) { }
            Console.ForegroundColor = ConsoleColor.Green;
            Console.WriteLine();
            Console.WriteLine("  Audarr ripping station " + Agent.Version);
            Console.ResetColor();
            string server = null, token = null;
            try
            {
                if (File.Exists(ConfigPath()))
                {
                    Dictionary<string, object> cfg = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(ConfigPath()));
                    server = (string)cfg["server"]; token = (string)cfg["token"];
                }
            }
            catch (Exception) { }
            // AudarrRipper.exe <address> <code> [--headless]  pairs without questions; --headless = started by Audarr
            // itself (local station): never prompt or wait for a key, exit instead
            bool headless = Array.IndexOf(args, "--headless") >= 0;
            List<string> pos = new List<string>();
            foreach (string a in args) if (a != "--headless") pos.Add(a);
            string presetServer = pos.Count >= 2 ? pos[0] : null, presetCode = pos.Count >= 2 ? pos[1] : null;
            if (headless && presetCode == null) { Console.WriteLine("  --headless needs <address> <code>"); return 2; }
            if (presetCode != null || string.IsNullOrEmpty(token))
            {
                if (!Pair(ref server, ref token, presetServer, presetCode)) { if (!headless) Pause(); return 1; }
            }
            while (true)
            {
                Console.ForegroundColor = ConsoleColor.DarkGray;
                Console.WriteLine("  Server: " + server);
                Console.WriteLine("  Keep this window open while ripping. Close it when you are done.");
                Console.ResetColor();
                Console.WriteLine();
                try
                {
                    new Agent(server, token).Run();
                    break;
                }
                catch (UnauthorizedAccessException e)
                {
                    if (headless) return 3;
                    Console.ForegroundColor = ConsoleColor.Yellow;
                    Console.WriteLine("  " + e.Message + " Pair again:");
                    Console.ResetColor();
                    try { File.Delete(ConfigPath()); } catch (Exception) { }
                    token = null;
                    if (!Pair(ref server, ref token, null, null)) break;
                }
                catch (Exception e)
                {
                    Console.ForegroundColor = ConsoleColor.Red;
                    Console.WriteLine("  Stopped: " + e.Message);
                    Console.ResetColor();
                    break;
                }
            }
            if (!headless) Pause();
            return 0;
        }

        static void Pause()
        {
            Console.WriteLine();
            Console.WriteLine("  Press any key to close.");
            try { Console.ReadKey(true); } catch (Exception) { }
        }
    }
}
