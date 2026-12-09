// ppcsql.exe - SQL Server access for PMS MANAGER Importer through the SQL client built into Windows (.NET Framework 4,
// System.Data.SqlClient), so no sqlcmd / bcp / ODBC driver has to be installed on the PC.
// Built with the C# compiler that ships with Windows (tools\appsource.ps1 build). Added 2026-11-11.
//
// The connection string comes from the environment variable PPC_CONN (never on the command line).
//   ppcsql query   [--out FILE --fs SEP --rs SEP]   SQL text on stdin (UTF-8); rows of every result set as TSV,
//                                                   NULL as "NULL" (same shape as sqlcmd -W -h -1 -s TAB)
//   ppcsql runfile FILE                             script with GO separators
//   ppcsql bulk    TABLE TSVFILE ERRFILE            bulk insert a UTF-8 TSV (columns = table columns without identity,
//                                                   empty field = NULL); bad values are written to ERRFILE like bcp does
//   ppcsql putfile FILE MODELID [MB]                streams a file in MB-sized pieces into nav.ModelChunk (prints PROGRESS done total, SHA256 hex)
//   ppcsql getfile MODELID OUTFILE                  writes the pieces of nav.ModelChunk back into a file (prints PROGRESS)
//   ppcsql serve                                    stays running: many queries over stdin/stdout (see Serve)
//   ppcsql ping                                    prints server, database, login, version
using System;
using System.Collections.Generic;
using System.Data;
using System.Data.SqlClient;
using System.Globalization;
using System.IO;
using System.Text;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

static class PpcSql
{
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        if (args.Length > 0 && args[0] == "discover")
        {
            // SQL Server Browser answers a network broadcast: every SQL Server instance on the local network
            try
            {
                var t = System.Data.Sql.SqlDataSourceEnumerator.Instance.GetDataSources();
                foreach (DataRow r in t.Rows)
                {
                    string inst = r["InstanceName"] as string;
                    Console.WriteLine(r["ServerName"] + (string.IsNullOrEmpty(inst) ? "" : "\\" + inst) + "\t" + r["Version"]);
                }
                return 0;
            }
            catch (Exception e) { Console.Error.WriteLine("Error: " + e.Message); return 1; }
        }
        string cs = Environment.GetEnvironmentVariable("PPC_CONN");
        if (string.IsNullOrEmpty(cs)) { Console.Error.WriteLine("Error: PPC_CONN is not set"); return 2; }
        if (args.Length == 0) { Console.Error.WriteLine("usage: ppcsql query|runfile|bulk|ping|discover"); return 2; }
        if (args[0] == "serve") return Serve(cs);
        try
        {
            using (var cn = new SqlConnection(cs))
            {
                cn.Open();
                switch (args[0])
                {
                    case "query": return Query(cn, args);                    case "runfile": return RunFile(cn, args[1]);
                    case "bulk": return Bulk(cn, args[1], args[2], args[3]);
                    case "putfile": return PutFile(cn, args[1], int.Parse(args[2]), args.Length > 3 ? int.Parse(args[3]) : 8);
                    case "getfile": return GetFile(cn, int.Parse(args[1]), args[2]);
                    case "ping":
                        var c = new SqlCommand("SELECT @@SERVERNAME, DB_NAME(), SUSER_SNAME(), CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(40))", cn);
                        using (var r = c.ExecuteReader()) { r.Read(); Console.WriteLine(r[0] + "\t" + r[1] + "\t" + r[2] + "\t" + r[3]); }
                        return 0;
                }
                Console.Error.WriteLine("Error: unknown command " + args[0]);
                return 2;
            }
        }
        catch (SqlException e)
        {
            foreach (SqlError er in e.Errors)
                Console.Error.WriteLine("Msg " + er.Number + ", Level " + er.Class + ", State " + er.State + ", Line " + er.LineNumber + "\n" + er.Message);
            return 1;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine("Error: " + e.Message);
            return 1;
        }
    }

    static string Arg(string[] a, string name, string def)
    {
        for (int i = 1; i < a.Length - 1; i++) if (a[i] == name) return a[i + 1];
        return def;
    }

    static string Fmt(SqlDataReader r, int i)
    {
        if (r.IsDBNull(i)) return "NULL";
        object v = r.GetValue(i);
        string t = r.GetDataTypeName(i).ToLowerInvariant();
        if (v is bool) return (bool)v ? "1" : "0";
        if (v is DateTime)
        {
            var d = (DateTime)v;
            if (t == "date") return d.ToString("yyyy-MM-dd", Inv);
            if (t == "smalldatetime") return d.ToString("yyyy-MM-dd HH:mm:ss", Inv);
            if (t == "datetime") return d.ToString("yyyy-MM-dd HH:mm:ss.fff", Inv);
            return d.Millisecond == 0 && d.Ticks % 10000000 == 0 ? d.ToString("yyyy-MM-dd HH:mm:ss", Inv) : d.ToString("yyyy-MM-dd HH:mm:ss.fffffff", Inv).TrimEnd('0');
        }
        if (v is double) return Short((double)v);
        if (v is float) return ((float)v).ToString("R", Inv);
        if (v is decimal) return ((decimal)v).ToString(Inv);
        if (v is byte[]) return "0x" + BitConverter.ToString((byte[])v).Replace("-", "");
        if (v is TimeSpan) return ((TimeSpan)v).ToString();
        if (v is DateTimeOffset) return ((DateTimeOffset)v).ToString("yyyy-MM-dd HH:mm:ss zzz", Inv);
        return Convert.ToString(v, Inv);
    }

    // shortest text that reads back as the same number (like Python / sqlcmd)
    static string Short(double d)
    {
        for (int p = 15; p <= 17; p++)
        {
            string t = d.ToString("G" + p, Inv);
            if (double.Parse(t, Inv) == d) return t.Contains("E") ? d.ToString("R", Inv) : t;
        }
        return d.ToString("R", Inv);
    }

    static int Query(SqlConnection cn, string[] a)
    {
        string sql;
        using (var sr = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false))) sql = sr.ReadToEnd();
        string outFile = Arg(a, "--out", null);
        string fs = Arg(a, "--fs", "\t").Replace("\\t", "\t");
        string rs = Arg(a, "--rs", "\n").Replace("\\n", "\n");
        TextWriter w = outFile == null ? Console.Out : new StreamWriter(outFile, false, new UTF8Encoding(false), 1 << 16);
        try { Rows(cn, sql, w, fs, rs, outFile == null); }
        finally { w.Flush(); if (outFile != null) w.Dispose(); }
        return 0;
    }

    // serve: stays running for many queries (opening a connection costs ~2.5 s; the pool keeps it open and resets the session
    // between queries). Request: "<database>\t<bytes>\n" + UTF-8 SQL. Answer: "OK|ERR\t<bytes>\n" + UTF-8 rows / error text.
    static int Serve(string cs)
    {
        Stream inp = Console.OpenStandardInput(), outp = Console.OpenStandardOutput();
        var enc = new UTF8Encoding(false);
        while (true)
        {
            var head = new List<byte>(); int c;
            while ((c = inp.ReadByte()) >= 0 && c != '\n') head.Add((byte)c);
            if (c < 0) return 0;
            string[] h = enc.GetString(head.ToArray()).Split('\t');
            byte[] q = new byte[int.Parse(h[1], Inv)];
            if (ReadFull(inp, q) < q.Length) return 0;
            string kind = "OK"; var w = new StringWriter(Inv);
            try
            {
                var b = new SqlConnectionStringBuilder(cs);
                if (h[0].Length > 0) b.InitialCatalog = h[0];
                using (var cn = new SqlConnection(b.ConnectionString)) { cn.Open(); Rows(cn, enc.GetString(q), w, "\t", "\n", true); }
            }
            catch (SqlException e)
            {
                kind = "ERR"; w = new StringWriter(Inv);
                foreach (SqlError er in e.Errors) w.WriteLine("Msg " + er.Number + ", Level " + er.Class + ", State " + er.State + ", Line " + er.LineNumber + "\n" + er.Message);
            }
            catch (Exception e) { kind = "ERR"; w = new StringWriter(Inv); w.WriteLine("Error: " + e.Message); }
            byte[] o = enc.GetBytes(w.ToString()), hd = enc.GetBytes(kind + "\t" + o.Length + "\n");
            outp.Write(hd, 0, hd.Length); outp.Write(o, 0, o.Length); outp.Flush();
        }
    }

    static void Rows(SqlConnection cn, string sql, TextWriter w, string fs, string rs, bool clean)   // clean: one row per line, tabs / line breaks inside values become spaces
    {
        {
            var cmd = new SqlCommand(sql, cn) { CommandTimeout = 0 };
            using (var r = cmd.ExecuteReader())
            {
                do
                {
                    if (r.FieldCount == 0) continue;
                    var sb = new StringBuilder();
                    while (r.Read())
                    {
                        sb.Clear();
                        for (int i = 0; i < r.FieldCount; i++)
                        {
                            if (i > 0) sb.Append(fs);
                            string s = Fmt(r, i);
                            if (clean) s = s.Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');
                            sb.Append(s);
                        }
                        sb.Append(rs);
                        w.Write(sb.ToString());
                    }
                } while (r.NextResult());
            }
        }
    }

    static int RunFile(SqlConnection cn, string path)
    {
        string text = File.ReadAllText(path, Encoding.UTF8);
        foreach (string batch in Regex.Split(text, @"^\s*GO\s*;?\s*$", RegexOptions.Multiline | RegexOptions.IgnoreCase))
        {
            if (batch.Trim().Length == 0) continue;
            new SqlCommand(batch, cn) { CommandTimeout = 0 }.ExecuteNonQuery();
        }
        Console.WriteLine("ok");
        return 0;
    }

    static int ReadFull(Stream s, byte[] buf)
    {
        int got = 0, n;
        while (got < buf.Length && (n = s.Read(buf, got, buf.Length - got)) > 0) got += n;
        return got;
    }

    static int PutFile(SqlConnection cn, string file, int id, int mb)
    {
        long len = new FileInfo(file).Length;
        byte[] buf = new byte[mb * 1024 * 1024];
        long done = 0; int seq = 0, n;
        using (var fs = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 1 << 20))
        using (var sha = SHA256.Create())
        {
            while ((n = ReadFull(fs, buf)) > 0)
            {
                sha.TransformBlock(buf, 0, n, null, 0);
                var c = new SqlCommand("INSERT nav.ModelChunk (ModelID, Seq, Data) VALUES (@i, @s, @d)", cn) { CommandTimeout = 1800 };
                c.Parameters.AddWithValue("@i", id);
                c.Parameters.AddWithValue("@s", seq);
                c.Parameters.Add("@d", SqlDbType.VarBinary, n).Value = n == buf.Length ? buf : SubArray(buf, n);
                c.ExecuteNonQuery();
                seq++; done += n;
                Console.WriteLine("PROGRESS	" + done + "	" + len);
            }
            sha.TransformFinalBlock(new byte[0], 0, 0);
            Console.WriteLine("SHA256	" + BitConverter.ToString(sha.Hash).Replace("-", "") + "	" + seq);
        }
        return 0;
    }

    static byte[] SubArray(byte[] b, int n) { var r = new byte[n]; Buffer.BlockCopy(b, 0, r, 0, n); return r; }

    static int GetFile(SqlConnection cn, int id, string outFile)
    {
        long total = Convert.ToInt64(new SqlCommand("SELECT SizeBytes FROM nav.Model WHERE ModelID = " + id, cn).ExecuteScalar());
        long done = 0;
        var cmd = new SqlCommand("SELECT Data FROM nav.ModelChunk WHERE ModelID = @i ORDER BY Seq", cn) { CommandTimeout = 0 };
        cmd.Parameters.AddWithValue("@i", id);
        using (var r = cmd.ExecuteReader())
        using (var fs = new FileStream(outFile, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
        {
            while (r.Read())
            {
                var b = (byte[])r[0];
                fs.Write(b, 0, b.Length);
                done += b.Length;
                Console.WriteLine("PROGRESS	" + done + "	" + total);
            }
        }
        return 0;
    }

    class Col { public string Name; public string Type; public Type Net; public int MaxLen; }

    static int Bulk(SqlConnection cn, string table, string tsv, string errFile)
    {
        // destination columns (identity excluded), in column order: the TSV is written in this order
        string[] p = table.Split('.');
        var cols = new List<Col>();
        var q = new SqlCommand("SELECT c.name, t.name, c.max_length FROM sys.columns c JOIN sys.types t ON t.user_type_id = c.user_type_id " +
                               "WHERE c.object_id = OBJECT_ID(@t) AND c.is_identity = 0 AND c.is_computed = 0 ORDER BY c.column_id", cn);
        q.Parameters.AddWithValue("@t", "[" + p[0] + "].[" + p[1] + "]");
        using (var r = q.ExecuteReader())
            while (r.Read())
            {
                string ty = r.GetString(1).ToLowerInvariant();
                int ml = r.GetInt16(2);
                if (ty == "nvarchar" || ty == "nchar") ml = ml < 0 ? -1 : ml / 2;
                cols.Add(new Col { Name = r.GetString(0), Type = ty, MaxLen = ml, Net = NetType(ty) });
            }
        if (cols.Count == 0) throw new Exception("table " + table + " not found");

        var dt = new DataTable();
        foreach (var c in cols) dt.Columns.Add(c.Name, c.Net);
        var bc = new SqlBulkCopy(cn, SqlBulkCopyOptions.KeepNulls | SqlBulkCopyOptions.TableLock, null)
        { DestinationTableName = "[" + p[0] + "].[" + p[1] + "]", BatchSize = 50000, BulkCopyTimeout = 0 };
        foreach (var c in cols) bc.ColumnMappings.Add(c.Name, c.Name);

        var errs = new StringBuilder();
        int rowNo = 0, bad = 0, total = 0;
        using (var sr = new StreamReader(tsv, new UTF8Encoding(false)))
        {
            string line;
            while ((line = sr.ReadLine()) != null)
            {
                rowNo++;
                string[] f = line.Split('\t');
                var row = dt.NewRow();
                bool ok = true;
                for (int i = 0; i < cols.Count; i++)
                {
                    string s = i < f.Length ? f[i] : "";
                    if (s.Length == 0) { row[i] = DBNull.Value; continue; }
                    string why;
                    object v = Parse(cols[i], s, out why);
                    if (why != null)
                    {
                        if (bad < 50) errs.Append("#@ Row " + rowNo + ", Column " + (i + 1) + ": " + why + " @#\n" + line + "\n");
                        bad++; ok = false; break;
                    }
                    row[i] = v;
                }
                if (!ok) continue;
                dt.Rows.Add(row);
                if (dt.Rows.Count >= 50000) { bc.WriteToServer(dt); total += dt.Rows.Count; dt.Clear(); }
            }
        }
        if (bad > 0)
        {
            File.WriteAllText(errFile, errs.ToString(), new UTF8Encoding(false));
            Console.WriteLine("Error = [ppcsql]" + bad + " row(s) with values that do not fit the table; nothing loaded");
            return 1;
        }
        if (dt.Rows.Count > 0) { bc.WriteToServer(dt); total += dt.Rows.Count; }
        Console.WriteLine(total + " rows copied.");
        return 0;
    }

    static Type NetType(string ty)
    {
        switch (ty)
        {
            case "int": return typeof(int);
            case "bigint": return typeof(long);
            case "smallint": return typeof(short);
            case "tinyint": return typeof(byte);
            case "bit": return typeof(bool);
            case "float": return typeof(double);
            case "real": return typeof(float);
            case "decimal": case "numeric": case "money": case "smallmoney": return typeof(decimal);
            case "date": case "datetime": case "datetime2": case "smalldatetime": return typeof(DateTime);
            case "uniqueidentifier": return typeof(Guid);
            default: return typeof(string);
        }
    }

    static readonly string[] DateFormats = { "yyyy-MM-dd", "yyyy-MM-dd HH:mm:ss", "yyyy-MM-ddTHH:mm:ss", "yyyy-MM-dd HH:mm:ss.FFFFFFF",
                                             "yyyy-MM-ddTHH:mm:ss.FFFFFFF", "yyyy-MM-dd HH:mm" };

    static object Parse(Col c, string s, out string why)
    {
        why = null;
        try
        {
            switch (c.Type)
            {
                case "int": return int.Parse(s, NumberStyles.Integer, Inv);
                case "bigint": return long.Parse(s, NumberStyles.Integer, Inv);
                case "smallint": return short.Parse(s, NumberStyles.Integer, Inv);
                case "tinyint": return byte.Parse(s, NumberStyles.Integer, Inv);
                case "bit": return s == "1" || s.Equals("true", StringComparison.OrdinalIgnoreCase);
                case "float": return double.Parse(s, NumberStyles.Float, Inv);
                case "real": return float.Parse(s, NumberStyles.Float, Inv);
                case "decimal": case "numeric": case "money": case "smallmoney": return decimal.Parse(s, NumberStyles.Float, Inv);
                case "date": case "datetime": case "datetime2": case "smalldatetime":
                    return DateTime.ParseExact(s, DateFormats, Inv, DateTimeStyles.None);
                case "uniqueidentifier": return Guid.Parse(s);
            }
        }
        catch (Exception) { why = "Invalid character value for cast specification"; return null; }
        if (c.MaxLen > 0 && s.Length > c.MaxLen) { why = "String data, right truncation"; return null; }
        return s;
    }
}
