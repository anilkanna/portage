"""Checks a Mac program without a Mac: python3 mac-check.py Portage.app arm64|x64
Every program file needs the right chip, a signature with correct checksums, and libraries that are inside or part of macOS."""
import collections, hashlib, os, struct, sys
root, arch = sys.argv[1], {"arm64": 0x0100000C, "x64": 0x01000007}[sys.argv[2]]; bad, n, mins = [], 0, collections.Counter()


def check(f, d, off=0):
    d = d[off:]; cpu, _, _, ncmds = struct.unpack_from("<IIII", d, 4)
    if cpu != arch: return "other"
    p, deps, rp, sig, me, my = 32, [], [], None, os.path.dirname(f), None
    for _ in range(ncmds):
        c, s = struct.unpack_from("<II", d, p); c &= 0x7FFFFFFF
        t = lambda: d[p + struct.unpack_from("<I", d, p + 8)[0]:p + s].split(b"\0")[0].decode()
        if c in (0xC, 0x18, 0x1F): deps.append((t(), c == 0x18))
        elif c == 0x1C: rp.append(t())
        elif c == 0x1D: sig = struct.unpack_from("<II", d, p + 8)
        elif c == 0x32: my = struct.unpack_from("<I", d, p + 12)[0]
        elif c == 0x24: my = struct.unpack_from("<I", d, p + 8)[0]
        p += s
    if my: mins[f"{my >> 16}.{my >> 8 & 255}"] += 1
    exe = root + "/Contents/MacOS" if "/parts/" not in f else (root + "/Contents/Resources/parts/" + ("pg/bin" if "/pg/" in f else "python/bin"))
    fix = lambda x: x.replace("@loader_path", me).replace("@executable_path", exe)
    for x, weak in deps:
        if x.startswith(("/usr/lib/", "/System/")) or weak: continue
        c = [fix(r) + x[6:] for r in rp] + [exe + "/../Frameworks" + x[6:]] if x.startswith("@rpath") else [fix(x)]
        if not any(os.path.exists(k) for k in c): bad.append((f, "library missing: " + x))
    if not sig: bad.append((f, "no signature")); return
    b = d[sig[0]:sig[0] + sig[1]]; ok = 0
    for i in range(struct.unpack_from(">I", b, 8)[0]):
        o = struct.unpack_from(">II", b, 12 + 8 * i)[1]; cd = b[o:]
        if struct.unpack_from(">I", cd)[0] != 0xFADE0C02: continue
        ho, _, _, slots, lim = struct.unpack_from(">IIIII", cd, 16); hs, ht, _, pg = cd[36:40]; pg = 1 << pg; H = {1: hashlib.sha1, 2: hashlib.sha256}[ht]
        for k in range(slots):
            if H(d[k * pg:min((k + 1) * pg, lim)]).digest()[:hs] != cd[ho + k * hs:ho + (k + 1) * hs]: bad.append((f, "wrong checksum in the signature")); break
        ok = 1
    if not ok: bad.append((f, "empty signature"))


for dp, _, fs in os.walk(root):
    for x in fs:
        f = os.path.join(dp, x)
        if os.path.islink(f): continue
        with open(f, "rb") as h: m = h.read(4)
        if m == b"\xcf\xfa\xed\xfe": n += 1; check(f, open(f, "rb").read()) == "other" and bad.append((f, "other chip"))
        elif m == b"\xca\xfe\xba\xbe" and not f.endswith(".class"):
            d = open(f, "rb").read(); r = [check(f, d, struct.unpack_from(">IIIII", d, 8 + 20 * i)[2]) for i in range(struct.unpack_from(">I", d, 4)[0])]; n += 1
            if all(x == "other" for x in r): bad.append((f, "other chip"))
c = collections.Counter(w.split(":")[0] for _, w in bad); print(sys.argv[2], n, "program files, needs macOS", mins.most_common(6), "problems:", dict(c))
for f, w in bad[:8]: print("  ", f.split(".app/")[-1], "|", w)
sys.exit(bool(bad))
