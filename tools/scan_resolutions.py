#!/usr/bin/env python3
"""J2ME resolution analysis V5.3, consolidated distribution.

Linux/POSIX, Python 3.9+, standard library only. No Java execution.
Display candidates are hypotheses, not verified device compatibility.
Run with --help for options. The embedded components are ordinary Python
source, loaded into separate in-memory namespaces to preserve V5 semantics.
"""
import sys
import types
import hashlib
from pathlib import Path

VERSION = '5.3-standalone.2'
# The scanner components below are the original V5.1 dependencies. Their
# standalone CLI functions are retained but never invoked by the pipeline.
# No component is written to disk or imported from adjacent source files.
_EMBEDDED = {}

# ==========================================================================
# scan_j2me_resolution
# ==========================================================================
_EMBEDDED['scan_j2me_resolution'] = (
r'''#!/usr/bin/env python3
"""Collect resolution evidence from a reproducible random sample of JARs."""
import argparse
import collections
import csv
import hashlib
import io
import json
import random
import re
import struct
import time
import zipfile
from pathlib import Path, PurePosixPath

DIM = re.compile(r'(?<!\d)(\d{2,4})\s*[xX×хХ*,]\s*(\d{2,4})(?!\d)')
KEY = re.compile(r'display|screen|canvas|resolution', re.I)
EXT = {'.png', '.gif', '.jpg', '.jpeg', '.jpe'}
MAX_JAR = 64 * 1024**2
MAX_MANIFEST = 1024**2
JPEG_SOF = {0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf}


def dims(s):
    return sorted({f'{int(w)}x{int(h)}' for w,h in DIM.findall(s)
                   if 64 <= int(w) <= 1200 and 64 <= int(h) <= 1200})


def manifest_attrs(data):
    # Unfold continuation lines before decoding, including split UTF-8 sequences.
    data = re.sub(br'\r\n|\r', b'\n', data)
    data = data.replace(b'\n ', b'')
    out = {}
    for line in data.split(b'\n'):
        if not line:  # main section only
            break
        k, sep, v = line.partition(b':')
        if sep:
            k = k.decode('utf-8', 'replace')
            if KEY.search(k):
                out[k] = v.decode('utf-8', 'replace').strip()
    return out


def image_dims(f):
    h = f.read(24)
    if h[:8] == b'\x89PNG\r\n\x1a\n' and len(h) == 24 and h[12:16] == b'IHDR':
        return struct.unpack('>II', h[16:24])
    if h[:6] in (b'GIF87a', b'GIF89a') and len(h) >= 10:
        return struct.unpack('<HH', h[6:10])
    if h[:2] != b'\xff\xd8':
        return None
    # JPEG dimensions are in a start-of-frame segment, not a fixed offset.
    h = h + f.read(256 * 1024 - len(h))
    p = 2
    while p < len(h) and h[p] == 0xff:
        while p < len(h) and h[p] == 0xff:
            p += 1
        if p >= len(h):
            break
        marker = h[p]; p += 1
        if marker in (0xd9, 0xda, 0):
            break
        if marker in (0x01, 0xd8) or 0xd0 <= marker <= 0xd7:
            continue
        if p + 2 > len(h):
            break
        n = int.from_bytes(h[p:p+2], 'big')
        if n < 2 or p + n > len(h):
            break
        if marker in JPEG_SOF and n >= 8:
            height, width = struct.unpack('>HH', h[p+3:p+7])
            return width, height
        p += n
    return None


def inspect(name, data):
    attrs, images, errors = {}, [], []
    row = {'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data),
           'filename_dimensions': dims(PurePosixPath(name).name),
           'directory_dimensions': dims(str(PurePosixPath(name).parent))}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as jar:
            for entry in jar.infolist():
                if entry.is_dir():
                    continue
                try:
                    if entry.filename.upper() == 'META-INF/MANIFEST.MF':
                        if entry.file_size > MAX_MANIFEST:
                            errors.append('manifest exceeds size limit')
                        else:
                            attrs.update(manifest_attrs(jar.read(entry)))
                    elif PurePosixPath(entry.filename).suffix.lower() in EXT:
                        with jar.open(entry) as f:
                            wh = image_dims(f)
                        if wh and min(wh) > 0:
                            images.append([entry.filename, *wh])
                        else:
                            errors.append('unreadable image header: ' + entry.filename)
                except Exception as e:
                    errors.append(f'{entry.filename}: {type(e).__name__}: {e}')
    except Exception as e:
        errors.append(f'JAR: {type(e).__name__}: {e}')
    row.update(manifest_attributes=attrs,
               manifest_dimensions=sorted({d for v in attrs.values() for d in dims(v)}),
               image_dimensions=images,
               image_dimension_counts=dict(collections.Counter(f'{w}x{h}' for _,w,h in images)),
               errors=errors)
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path, help='ZIP containing JARs, or extracted directory')
    p.add_argument('--sample', type=int, default=10000, help='0 = all entries')
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--output', type=Path, default=Path('resolution_sample.csv'))
    a = p.parse_args()
    if a.sample < 0:
        p.error('--sample must be nonnegative')
    start = time.perf_counter()
    outer = None
    try:
        if a.source.is_dir():
            entries = sorted((x for x in a.source.rglob('*') if x.is_file() and x.suffix.lower() == '.jar'))
            name = lambda x: x.relative_to(a.source).as_posix()
            size = lambda x: x.stat().st_size
            read = lambda x: x.read_bytes()
        else:
            outer = zipfile.ZipFile(a.source)
            entries = [x for x in outer.infolist() if not x.is_dir() and x.filename.lower().endswith('.jar')]
            name = lambda x: x.filename
            size = lambda x: x.file_size
            read = lambda x: outer.read(x)
        total = len(entries)
        print(f'Found {total:,} JAR entries', flush=True)
        if not total:
            raise SystemExit('No directly accessible .jar entries found. Nested archives are not scanned.')
        if a.sample and a.sample < total:
            entries = random.Random(a.seed).sample(entries, a.sample)
        # Read ZIP samples in physical archive order to reduce unnecessary seeking.
        if outer:
            entries.sort(key=lambda x: x.header_offset)
        a.output.parent.mkdir(parents=True, exist_ok=True)
        fields = ['path','sha256','size','filename_dimensions','directory_dimensions',
                  'manifest_attributes','manifest_dimensions','image_dimensions','image_dimension_counts','errors']
        stats = collections.Counter(); hashes = set()
        scan_start = time.perf_counter()
        with a.output.open('x', encoding='utf-8', newline='') as out:
            writer = csv.DictWriter(out, fieldnames=fields)
            writer.writeheader()
            for i, entry in enumerate(entries, 1):
                n = name(entry)
                try:
                    if size(entry) > MAX_JAR:
                        raise ValueError('JAR exceeds 64 MiB safety limit')
                    r = inspect(n, read(entry))
                except Exception as e:
                    r = {'path': n, 'errors': [f'{type(e).__name__}: {e}']}
                if r.get('sha256'):
                    hashes.add(r['sha256'])
                for k in ('filename_dimensions','directory_dimensions','manifest_attributes',
                          'manifest_dimensions','image_dimensions','errors'):
                    stats[k] += bool(r.get(k))
                writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict,list)) else v for k,v in r.items()})
                if i % 1000 == 0 or i == len(entries):
                    out.flush()
                    elapsed = time.perf_counter() - scan_start
                    print(f'{i:,}/{len(entries):,} | {i/max(elapsed, 0.001):,.1f} JARs/s', flush=True)
        print(f'\nEntries scanned: {len(entries):,}\nUnique SHA-256 hashes: {len(hashes):,}')
        for k,v in stats.items():
            print(f'{k}: {v:,} ({v/len(entries):.1%})')
        print(f'Total elapsed: {time.perf_counter()-start:.2f} seconds\nCSV: {a.output}')
        print('Image dimensions are raw evidence, not detected screen resolutions.')
    finally:
        if outer:
            outer.close()

if __name__ == '__main__':
    main()
'''
)

# ==========================================================================
# scan_j2me_packed_resources
# ==========================================================================
_EMBEDDED['scan_j2me_packed_resources'] = (
r'''#!/usr/bin/env python3
"""Find intact image headers in non-image JAR resources; retain evidence, not resolutions."""
import argparse
import collections
import csv
import hashlib
import json
import re
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path, PurePosixPath

CANDIDATES = set(''' "'''" r'''96x64 96x65 96x96 101x80 104x80 120x160 128x96 128x128
128x160 130x130 132x176 160x128 176x208 176x220 208x208 208x176 220x176
240x320 320x240 240x400 400x240 240x432 432x240 320x480 480x320 352x416
416x352 360x640 640x360 480x800 800x480''' "'''" r'''.split())
EXT = {'.png', '.gif', '.jpg', '.jpeg', '.jpe'}
SIG = re.compile(b'\x89PNG\r\n\x1a\n|GIF8[79]a|\xff\xd8\xff')
SOF = {0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf}
MIB = 1024**2


def header(data, p, sig):
    if sig.startswith(b'\x89PNG'):
        if p+33 > len(data) or data[p+8:p+16] != b'\x00\x00\x00\x0dIHDR':
            return None
        if zlib.crc32(data[p+12:p+29]) != int.from_bytes(data[p+29:p+33], 'big'):
            return None
        w,h,depth,color,comp,filt,inter = struct.unpack_from('>IIBBBBB',data,p+16)
        if depth not in {0:{1,2,4,8,16},2:{8,16},3:{1,2,4,8},4:{8,16},6:{8,16}}.get(color,set()) or comp or filt or inter not in (0,1):
            return None
        return 'PNG',w,h
    if sig.startswith(b'GIF'):
        if p+13 > len(data): return None
        w,h,packed = struct.unpack_from('<HHB',data,p+6)
        q = p+13 + (3*(2**((packed&7)+1)) if packed&128 else 0)
        if q >= len(data) or data[q] not in (0x21,0x2c): return None
        return 'GIF',w,h
    # A JPEG SOF must be reached through well-formed marker segments.
    q=p+2; end=min(len(data),p+256*1024)
    while q<end and data[q]==255:
        while q<end and data[q]==255: q+=1
        if q>=end: break
        marker=data[q]; q+=1
        if marker in (0,0xd8,0xd9,0xda): break
        if marker==1 or 0xd0<=marker<=0xd7: continue
        if q+2>end: break
        n=int.from_bytes(data[q:q+2],'big')
        if n<2 or q+n>end: break
        if marker in SOF and n>=11:
            precision,h,w,components=struct.unpack_from('>BHHB',data,q+2)
            if 2<=precision<=16 and 1<=components<=4 and n==8+3*components:
                return 'JPEG',w,h
            break
        q+=n
    return None


def scan_resource(data, name, max_hits=2000):
    hits=[]
    for match in SIG.finditer(data):
        h=header(data,match.start(),match.group())
        if h and 0<h[1]<=32768 and 0<h[2]<=32768:
            fmt,w,height=h
            hits.append({'resource':name,'offset':match.start(),'format':fmt,'width':w,'height':height})
            if len(hits)>=max_hits: return hits, True
    return hits, False


def scan_jar(root,row,entry_limit,jar_limit):
    hits=[]; errors=[]; skipped=[]; read_bytes=0; resources=0; actual=''
    try:
        path=(root / row['path']).resolve()
        if not path.is_relative_to(root): raise ValueError('path outside JAR root')
        if path.stat().st_size>64*MIB: raise ValueError('JAR exceeds 64 MiB')
        data=path.read_bytes(); actual=hashlib.sha256(data).hexdigest()
        if actual!=row['sha256']: raise ValueError('SHA-256 mismatch; not scanned')
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as jar:
            for ent in jar.infolist():
                suffix=PurePosixPath(ent.filename).suffix.lower()
                if ent.is_dir() or suffix in EXT or suffix=='.class' or ent.filename.upper().startswith('META-INF/'):
                    continue
                if ent.file_size>entry_limit or read_bytes+ent.file_size>jar_limit:
                    skipped.append(ent.filename); continue
                read_bytes+=ent.file_size
                try:
                    with jar.open(ent) as f:
                        raw=f.read(entry_limit+1)
                    if len(raw)>entry_limit: raise ValueError('resource exceeds limit')
                    resources+=1
                    found,capped=scan_resource(raw,ent.filename)
                    hits.extend(found)
                    if capped: skipped.append(ent.filename+' (hit cap)')
                    if len(hits)>=10000:
                        skipped.append('(JAR hit cap; remaining resources not scanned)'); break
                except Exception as e: errors.append(f'{ent.filename}: {type(e).__name__}: {e}')
    except Exception as e: errors.append(f'{type(e).__name__}: {e}')
    return hits,errors,skipped,read_bytes,resources,actual


def dump(x): return json.dumps(x,ensure_ascii=False,separators=(',',':'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path,help='extracted JAR directory')
    p.add_argument('baseline',type=Path,help='interpreted CSV from phase 2')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--entry-mib',type=int,default=16)
    p.add_argument('--jar-mib',type=int,default=64)
    a=p.parse_args(); root=a.root.resolve()
    if not root.is_dir(): p.error('root is not a directory')
    if min(a.entry_mib,a.jar_mib)<=0: p.error('limits must be positive')
    csv.field_size_limit(sys.maxsize)
    with a.baseline.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    if not rows or not {'path','sha256','status','image_evidence'} <= rows[0].keys(): p.error('expected nonempty interpreted CSV')
    if len({r['sha256'] for r in rows})!=len(rows) or any(not re.fullmatch('[0-9a-f]{64}',r['sha256']) for r in rows): p.error('expected unique valid SHA-256 hashes in baseline')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fields=['path','sha256','actual_sha256','baseline_status','resources_scanned','resource_bytes','image_hits','candidate_dimensions','new_candidate_dimensions','errors','skipped_resources']
    stats=collections.Counter(); formats=collections.Counter(); sizes=collections.Counter(); gained=collections.Counter(); start=time.perf_counter()
    print(f'Baseline: {len(rows):,} JARs',flush=True)
    with a.output.open('x',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for i,row in enumerate(rows,1):
            hits,errors,skipped,nbytes,nres,actual=scan_jar(root,row,a.entry_mib*MIB,a.jar_mib*MIB)
            dims={f"{h['width']}x{h['height']}" for h in hits}&CANDIDATES
            new=dims-set(json.loads(row['image_evidence']))
            stats['JARs with hidden image headers']+=bool(hits)
            stats['Hidden image headers']+=len(hits)
            stats['JARs with candidate dimensions']+=bool(dims)
            stats['JARs with new image candidate dimensions']+=bool(new)
            stats['Previously unidentified JARs']+=row['status']=='no_candidate'
            stats['Previously unidentified JARs with new candidates']+=row['status']=='no_candidate' and bool(new)
            stats['JARs with errors']+=bool(errors)
            stats['JARs with skipped or capped resources']+=bool(skipped)
            stats['SHA-256 verified JARs']+=actual==row['sha256']
            stats['Resources scanned']+=nres;stats['Resource bytes budgeted']+=nbytes
            formats.update(h['format'] for h in hits);sizes.update(dims)
            if row['status']=='no_candidate': gained.update(new)
            writer.writerow(dict(path=row['path'],sha256=row['sha256'],actual_sha256=actual,baseline_status=row['status'],resources_scanned=nres,resource_bytes=nbytes,image_hits=dump(hits),candidate_dimensions=dump(sorted(dims)),new_candidate_dimensions=dump(sorted(new)),errors=dump(errors),skipped_resources=dump(skipped)))
            if i%1000==0 or i==len(rows):
                f.flush();print(f'{i:,}/{len(rows):,} | {i/max(time.perf_counter()-start,.001):,.1f} JARs/s',flush=True)
    print('\nResults:')
    for k,v in stats.items(): print(f'{k}: {v:,}')
    for k,v in formats.most_common(): print(f'{k} headers: {v:,}')
    print('New candidates among previously unidentified JARs (JAR counts; can overlap):')
    for k,v in gained.most_common(): print(f'  {k}: {v:,}')
    print(f'Elapsed: {time.perf_counter()-start:.2f}s\nCSV: {a.output}')
    print('Header evidence only; neither complete images nor screen resolutions are verified.')

if __name__=='__main__': main()
'''
)

# ==========================================================================
# scan_j2me_bytecode
# ==========================================================================
_EMBEDDED['scan_j2me_bytecode'] = (
r'''#!/usr/bin/env python3
"""Conservative static J2ME bytecode evidence scanner. Never executes Java.
Usage: scan_j2me_bytecode.py JAR_ROOT COMBINED_CSV --output OUTPUT_CSV
No dependencies beyond Python 3.9+. Candidate evidence is not a verified screen size.
"""
import argparse
import collections
import csv
import hashlib
import io
import json
import re
import struct
import time
import zipfile
from pathlib import Path

CANDIDATES = set(''' "'''" r'''96x64 96x65 96x96 101x80 104x80 120x160 128x96 128x128
128x160 130x130 132x176 160x128 176x208 176x220 208x208 208x176 220x176
240x320 320x240 240x400 400x240 240x432 432x240 320x480 480x320 352x416
416x352 360x640 640x360 480x800 800x480''' "'''" r'''.split())
LCD = 'javax/microedition/lcdui/'
CANVAS = {LCD+'Canvas',LCD+'game/GameCanvas',LCD+'Displayable',
          'com/nokia/mid/ui/FullCanvas', 'com/siemens/mp/color_game/GameCanvas'}
MIB=1024**2
UNKNOWN=None
THIS=('this',)

def dump(x): return json.dumps(x,ensure_ascii=True,separators=(',',':'))
def dim(w,h):
    return f'{w}x{h}' if type(w) is int and type(h) is int and 1<=w<=4096 and 1<=h<=4096 else None

def u2(b,p): return struct.unpack_from('>H',b,p)[0]
def s2(b,p): return struct.unpack_from('>h',b,p)[0]
def s4(b,p): return struct.unpack_from('>i',b,p)[0]

class Reader:
    def __init__(self,b): self.b=b; self.p=0
    def take(self,n):
        if n<0 or self.p+n>len(self.b): raise ValueError('truncated class structure')
        out=self.b[self.p:self.p+n]; self.p+=n; return out
    def u1(self): return self.take(1)[0]
    def u2(self): return int.from_bytes(self.take(2),'big')
    def u4(self): return int.from_bytes(self.take(4),'big')

class ClassFile:
    def __init__(self,data):
        r=Reader(data)
        if r.u4()!=0xcafebabe: raise ValueError('bad class magic')
        r.u2(); r.u2(); n=r.u2(); self.cp=[None]*n; i=1
        while i<n:
            t=r.u1()
            if t==1: v=r.take(r.u2()).decode('utf-8','replace')
            elif t==3: v=int.from_bytes(r.take(4),'big',signed=True)
            elif t==4: v=r.take(4)
            elif t in (5,6):
                v=r.take(8); self.cp[i]=(t,v); i+=2; continue
            elif t in (7,8,16,19,20): v=r.u2()
            elif t in (9,10,11,12,17,18): v=(r.u2(),r.u2())
            elif t==15: v=(r.u1(),r.u2())
            else: raise ValueError(f'unknown constant pool tag {t}')
            self.cp[i]=(t,v); i+=1
        r.u2(); self.name=self.cls(r.u2()); sup=r.u2(); self.super=self.cls(sup) if sup else ''
        r.take(2*r.u2())
        for _ in range(r.u2()):
            r.take(6)
            for _ in range(r.u2()): r.u2(); r.take(r.u4())
        self.methods=[]
        for _ in range(r.u2()):
            access=r.u2(); name=self.utf(r.u2()); desc=self.utf(r.u2())
            for _ in range(r.u2()):
                attr=self.utf(r.u2()); payload=r.take(r.u4())
                if attr=='Code':
                    q=Reader(payload); q.u2(); q.u2(); code=q.take(q.u4()); handlers=[]
                    for _ in range(q.u2()):
                        start,end,handler,catch=struct.unpack('>HHHH',q.take(8)); handlers.append(handler)
                    self.methods.append((access,name,desc,code,handlers))
    def entry(self,i,*tags):
        if not 0<i<len(self.cp) or self.cp[i] is None or self.cp[i][0] not in tags: raise ValueError('bad constant pool reference')
        return self.cp[i][1]
    def utf(self,i): return self.entry(i,1)
    def cls(self,i): return self.utf(self.entry(i,7))
    def ref(self,i):
        owner,nt=self.entry(i,9,10,11); name,desc=self.entry(nt,12)
        return self.cls(owner),self.utf(name),self.utf(desc)
    def integer(self,i):
        return self.cp[i][1] if 0<i<len(self.cp) and self.cp[i] and self.cp[i][0]==3 else None

# JVM opcode lengths, including variable-length switch and wide instructions.
LENS={0x10:2,0x11:3,0x12:2,0x13:3,0x14:3,0x84:3,0xa9:2,
      0xb9:5,0xba:5,0xbc:2,0xc5:4,0xc8:5,0xc9:5}
for op in range(0x15,0x1a): LENS[op]=2
for op in range(0x36,0x3b): LENS[op]=2
for op in list(range(0x99,0xa9))+list(range(0xb2,0xb9))+[0xbb,0xbd,0xc0,0xc1,0xc6,0xc7]: LENS[op]=3
BRANCH=set(range(0x99,0xaa))|{0xaa,0xab,0xc6,0xc7,0xc8,0xc9}
ENDS=BRANCH|set(range(0xac,0xb2))|{0xbf}

def decode(code,handlers):
    ins=[]; boundaries={0,*handlers}; p=0
    while p<len(code):
        op=code[p]; n=LENS.get(op,1)
        if op in (0xaa,0xab):
            q=(p+4)&~3; default=s4(code,q); boundaries.add(p+default)
            if op==0xaa:
                lo,hi=s4(code,q+4),s4(code,q+8); count=hi-lo+1; start=q+12; stride=4; off=0
            else:
                count=s4(code,q+4); start=q+8; stride=8; off=4
            if count<0 or count>(len(code)-start)//stride: raise ValueError('invalid switch length')
            for i in range(count): boundaries.add(p+s4(code,start+i*stride+off))
            n=start+count*stride-p
        elif op==0xc4:
            if p+1>=len(code): raise ValueError('truncated wide')
            sub=code[p+1]; n=6 if sub==0x84 else 4
            if sub not in set(range(0x15,0x1a))|set(range(0x36,0x3b))|{0x84,0xa9}: raise ValueError('invalid wide opcode')
            if sub==0xa9: boundaries.add(p+n)
        elif op in set(range(0x99,0xa9))|{0xc6,0xc7,0xc8,0xc9}:
            boundaries.add(p+(s4(code,p+1) if op in (0xc8,0xc9) else s2(code,p+1)))
        if op>0xc9: raise ValueError(f'unsupported opcode {op:02x}')
        if p+n>len(code): raise ValueError('truncated instruction')
        if op in ENDS: boundaries.add(p+n)
        ins.append((p,op,code[p+1:p+n])); p+=n
    valid={p for p,_,_ in ins}|{len(code)}
    if not boundaries<=valid: raise ValueError('invalid branch target')
    return ins,boundaries

def descriptor(d):
    if not d.startswith('('): raise ValueError('bad method descriptor')
    p=1; args=[]
    while p<len(d) and d[p]!=')':
        start=p
        while d[p]=='[': p+=1
        if d[p]=='L': p=d.index(';',p)+1
        elif d[p] in 'BCDFIJSZ': p+=1
        else: raise ValueError('bad argument descriptor')
        args.append(d[start:p])
    if p>=len(d)-1: raise ValueError('bad return descriptor')
    return args,d[p+1:]

def axis_field(name):
    s=re.sub(r'[^a-z0-9]','',name.lower())
    # Deliberately exclude generic width/height: often sprite or widget fields.
    m=re.fullmatch(r'(screen|display|canvas|viewport|resolution)(width|height|w|h)',s)
    if m: return m[1], 'w' if m[2] in ('width','w') else 'h'
    m=re.fullmatch(r'(width|height)(screen|display|canvas|viewport)',s)
    if m: return m[2], 'w' if m[1]=='width' else 'h'
    return None


def scan_method(cls,method,canvas_owner):
    access,name,desc,code,handlers=method
    instructions,boundaries=decode(code,handlers)
    stack=[]; locals_={}; fields={}; comparisons=collections.defaultdict(lambda: {'w':set(),'h':set()})
    hits=[]; runtime=collections.Counter(); block=0; p=0
    def pop(): return stack.pop() if stack else UNKNOWN
    def push(x=UNKNOWN): stack.append(x)
    def hit(kind,w,h,owner='',api='',offset=None):
        d=dim(w,h)
        if d: hits.append({'kind':kind,'size':d,'class':cls.name,'method':name,'descriptor':desc,'offset':p if offset is None else offset,'owner':owner,'api':api})
    def flush_fields():
        for (owner,prefix,receiver),axes in fields.items():
            if len(axes['w'])==len(axes['h'])==1:
                (w,wp),=axes['w']; (h,hp),=axes['h']
                hit('named_dimension_fields',w,h,owner,prefix,max(wp,hp))
        fields.clear()
    for p,op,b in instructions:
        if p in boundaries:
            flush_fields(); stack.clear(); locals_.clear(); block=p
            if p==0 and not access&8: locals_[0]=THIS
        # category-1 abstract stack suffix. Unknown or unsupported effects never leave stale values.
        if 0x02<=op<=0x08: push(op-3)
        elif op==0x01: push()
        elif op==0x10: push(int.from_bytes(b,'big',signed=True))
        elif op==0x11: push(int.from_bytes(b,'big',signed=True))
        elif op in (0x12,0x13): push(cls.integer(int.from_bytes(b,'big')))
        elif op in (0x15,0x19): push(locals_.get(b[0]))
        elif 0x1a<=op<=0x1d: push(locals_.get(op-0x1a))
        elif 0x2a<=op<=0x2d: push(locals_.get(op-0x2a))
        elif op in (0x36,0x3a): locals_[b[0]]=pop()
        elif 0x3b<=op<=0x3e: locals_[op-0x3b]=pop()
        elif 0x4b<=op<=0x4e: locals_[op-0x4b]=pop()
        elif op==0x84:
            v=locals_.get(b[0]); locals_[b[0]]=v+int.from_bytes(b[1:],'big',signed=True) if type(v) is int else None
        elif op==0xc4:
            sub=b[0]; idx=u2(b,1)
            if sub in (0x15,0x19): push(locals_.get(idx))
            elif sub in (0x36,0x3a): locals_[idx]=pop()
            elif sub==0x84:
                v=locals_.get(idx); locals_[idx]=v+s2(b,3) if type(v) is int else None
            else: stack.clear(); locals_.clear()
        elif op==0x57: pop()
        elif op==0x59:
            v=pop(); push(v); push(v)
        elif op==0x5f:
            a=pop(); c=pop(); push(a); push(c)
        elif op in (0x60,0x64,0x68,0x7e,0x80,0x82):
            y=pop(); x=pop(); v=None
            if type(x) is int and type(y) is int:
                v={0x60:lambda:x+y,0x64:lambda:x-y,0x68:lambda:x*y,0x7e:lambda:x&y,0x80:lambda:x|y,0x82:lambda:x^y}[op]()
                v=(v+2**31)%2**32-2**31
            push(v)
        elif op==0x74:
            x=pop(); push(((-x+2**31)%2**32)-2**31 if type(x) is int else None)
        elif op in (0xb2,0xb3,0xb4,0xb5):
            owner,field,fd=cls.ref(u2(b,0))
            if fd in ('J','D'): stack.clear(); continue
            if op in (0xb2,0xb4):
                if op==0xb4: pop()
                push()
            else:
                value=pop(); receiver=pop() if op==0xb5 else ('static',)
                axis=axis_field(field)
                if fd=='I' and type(value) is int and axis and receiver in (THIS,('static',)):
                    key=(owner,axis[0],receiver); a=fields.setdefault(key,{'w':set(),'h':set()})
                    a[axis[1]].add((value,p))
        elif op in (0xb6,0xb7,0xb8,0xb9):
            owner,api,md=cls.ref(u2(b,0)); argtypes,ret=descriptor(md)
            if any(x in ('J','D') for x in argtypes) or ret in ('J','D'):
                stack.clear(); continue
            args=[pop() for _ in argtypes][::-1]
            if op!=0xb8: pop()
            out=None
            if owner==LCD+'Image' and api=='createImage' and md=='(II)Ljavax/microedition/lcdui/Image;' and op==0xb8:
                hit('image_buffer',*args,owner,api)
            elif owner==LCD+'Graphics' and md=='(IIII)V' and api in ('setClip','clipRect','fillRect','drawRect') and args[:2]==[0,0]:
                hit({'setClip':'origin_set_clip','clipRect':'origin_clip_rect','fillRect':'origin_fill_rect','drawRect':'origin_draw_rect'}[api],*args[2:],owner,api)
            elif canvas_owner(owner) and api in ('getWidth','getHeight') and md=='()I' and op!=0xb8:
                axis='w' if api=='getWidth' else 'h'; runtime[api]+=1; out=('canvas_axis',axis)
            if ret!='V': push(out)
        elif 0x9f<=op<=0xa4:
            y=pop(); x=pop()
            if type(x) is int: x,y=y,x
            if isinstance(x,tuple) and x[:1]==('canvas_axis',) and type(y) is int and 1<=y<=4096:
                # Only a weak method-level pairing, not proof of an active resolution.
                comparisons[owner_key(cls.name,name,desc)]['w' if x[1]=='w' else 'h'].add(y)
        elif op in ENDS: pass
        elif op==0x00: pass
        elif op==0xbb: push()
        elif op==0xc0: pass # checkcast preserves reference
        elif op==0xbe: pop(); push()
        elif op in (0xbc,0xbd): pop(); push()
        elif 0x2e<=op<=0x35 and op not in (0x2f,0x31): pop(); pop(); push()
        elif 0x4f<=op<=0x56 and op not in (0x50,0x52): pop(); pop(); pop()
        else:
            # Conservative fallback, including category-2 values and complex dup operations.
            stack.clear(); locals_.clear()
        if op in ENDS: stack.clear(); locals_.clear()
    flush_fields()
    for axes in comparisons.values():
        if len(axes['w'])==len(axes['h'])==1:
            hit('canvas_dimension_comparisons',next(iter(axes['w'])),next(iter(axes['h'])),cls.name,'getWidth/getHeight',-1)
    return hits,runtime

def owner_key(*parts): return parts

def scan_jar(root,row,max_class_bytes,max_jar_class_bytes):
    actual=''; errors=[]; skipped=[]; classes=[]; hits=[]; runtime=collections.Counter(); budget=0; methods=0; scanned=0
    try:
        path=(root/row['path']).resolve()
        if not path.is_relative_to(root): raise ValueError('path outside JAR root')
        if path.stat().st_size>64*MIB: raise ValueError('JAR exceeds 64 MiB')
        with path.open('rb') as f: data=f.read(64*MIB+1)
        if len(data)>64*MIB: raise ValueError('JAR exceeds 64 MiB')
        actual=hashlib.sha256(data).hexdigest()
        if actual!=row['sha256']: raise ValueError('SHA-256 mismatch; not scanned')
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for entry in z.infolist():
                if entry.is_dir() or not entry.filename.lower().endswith('.class'): continue
                if entry.file_size>max_class_bytes or budget+entry.file_size>max_jar_class_bytes:
                    skipped.append(entry.filename); continue
                budget+=entry.file_size
                try:
                    with z.open(entry) as f: raw=f.read(max_class_bytes+1)
                    if len(raw)>max_class_bytes: raise ValueError('class exceeds size cap')
                    classes.append(ClassFile(raw))
                except Exception as e: errors.append(f'{entry.filename}: {type(e).__name__}: {e}')
        parents={c.name:c.super for c in classes}; cache={}
        def is_canvas(owner):
            if owner not in cache:
                seen=set(); current=owner
                while current and current not in CANVAS and current not in seen:
                    seen.add(current); current=parents.get(current,'')
                cache[owner]=current in CANVAS
            return cache[owner]
        for c in classes:
            scanned+=1
            for m in c.methods:
                try:
                    new,rt=scan_method(c,m,is_canvas); methods+=1
                    hits.extend(new); runtime.update(rt)
                except Exception as e: errors.append(f'{c.name}.{m[1]}{m[2]}: {type(e).__name__}: {e}')
                if len(hits)>=10000: break
            if len(hits)>=10000:
                skipped.append('(JAR evidence cap; remaining methods not scanned)'); break
    except Exception as e: errors.append(f'{type(e).__name__}: {e}')
    return actual,hits,runtime,scanned,methods,budget,errors,skipped


def size_sort(values): return sorted(values,key=lambda d:(-int(d.split('x')[0])*int(d.split('x')[1]),d))

def interpret(row,hits,runtime):
    known=collections.defaultdict(collections.Counter)
    for h in hits:
        if h['size'] in CANDIDATES: known[h['size']][h['kind']]+=1
    # A context label, not a confidence or accuracy rating. Preserve every candidate.
    direct={d for d,k in known.items() if k['image_buffer'] or k['origin_set_clip'] or k['named_dimension_fields']}
    # Compare with all graphical candidates and explicit metadata, not only preferred size.
    image=set(json.loads(row['ranked_image_candidates'] or '[]'))
    metadata={m['size'] for m in json.loads(row['manifest_evidence'] or '[]')}
    metadata.update(json.loads(row['filename_dimensions'] or '[]')); metadata.update(json.loads(row['directory_dimensions'] or '[]'))
    all_old=image|metadata
    candidates=set(known)
    return {'bytecode_candidates':size_sort(candidates),'direct_context_candidates':size_sort(direct),
            'candidate_context_counts':{d:dict(known[d]) for d in size_sort(known)},
            'all_context_dimensions':size_sort({h['size'] for h in hits}),
            'new_candidates':size_sort(candidates-all_old),'agrees_with_baseline':size_sort(candidates&all_old),
            'agrees_with_preferred_image': bool(row['preferred_image_resolution'] in candidates),
            'disjoint_from_baseline':bool(candidates and all_old and not candidates&all_old),
            'runtime_dimension_calls':dict(runtime)}

FIELDS=['path','sha256','actual_sha256','baseline_status','baseline_preferred_image_resolution','scan_status',
        'classes_scanned','methods_scanned','class_bytes_budgeted','bytecode_candidates','direct_context_candidates',
        'candidate_context_counts','all_context_dimensions','new_candidates','agrees_with_baseline','agrees_with_preferred_image',
        'disjoint_from_baseline','runtime_dimension_calls','evidence_hits','errors','skipped_resources']
REQ={'path','sha256','status','preferred_image_resolution','ranked_image_candidates','manifest_evidence','filename_dimensions','directory_dimensions'}

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('jar_root',type=Path); ap.add_argument('baseline',type=Path)
    ap.add_argument('--output',type=Path,required=True); ap.add_argument('--max-class-mib',type=int,default=4); ap.add_argument('--max-jar-class-mib',type=int,default=32)
    ap.add_argument('--limit',type=int,default=None,help='only scan first N baseline rows for a smoke test')
    a=ap.parse_args(); root=a.jar_root.resolve()
    if not root.is_dir(): ap.error('JAR root must be an existing directory')
    if a.output.resolve()==a.baseline.resolve(): ap.error('output must differ from baseline')
    if a.output.resolve().is_relative_to(root): ap.error('output must be outside original JAR root')
    if a.max_class_mib<1 or a.max_jar_class_mib<1 or (a.limit is not None and a.limit<1): ap.error('limits must be positive')
    csv.field_size_limit(64*MIB)
    with a.baseline.open(encoding='utf-8-sig',newline='') as f:
        rd=csv.DictReader(f)
        if not REQ<=set(rd.fieldnames or []): ap.error('baseline missing required combined V2 columns: '+', '.join(sorted(REQ-set(rd.fieldnames or []))))
        rows=list(rd)
    if a.limit: rows=rows[:a.limit]
    seen=set()
    for r in rows:
        if not re.fullmatch('[a-f0-9]{64}',r['sha256']) or not r['path']: ap.error('invalid baseline path or SHA-256')
        key=(r['path'],r['sha256'])
        if key in seen: ap.error('duplicate baseline path/hash')
        seen.add(key)
    a.output.parent.mkdir(parents=True,exist_ok=True); tmp=a.output.with_name(a.output.name+'.partial')
    if tmp.exists(): ap.error(f'partial output exists: {tmp}; move or remove it before retrying')
    count=collections.Counter(); new_sizes=collections.Counter(); kinds=collections.Counter(); t=time.monotonic()
    print(f'Baseline: {len(rows):,} JARs',flush=True)
    with tmp.open('x',encoding='utf-8',newline='') as f:
        wr=csv.DictWriter(f,fieldnames=FIELDS); wr.writeheader()
        for i,row in enumerate(rows,1):
            actual,hits,runtime,classes,methods,budget,errors,skips=scan_jar(root,row,a.max_class_mib*MIB,a.max_jar_class_mib*MIB)
            info=interpret(row,hits,runtime)
            verified=actual==row['sha256']; unknown=row['status']=='no_candidate'; candidates=info['bytecode_candidates']; direct=info['direct_context_candidates']
            status='unverified' if not verified else 'partial' if errors or skips else 'ok' if classes else 'no_classes'
            result={'path':row['path'],'sha256':row['sha256'],'actual_sha256':actual,'baseline_status':row['status'],
                    'baseline_preferred_image_resolution':row['preferred_image_resolution'],'scan_status':status,'classes_scanned':classes,
                    'methods_scanned':methods,'class_bytes_budgeted':budget,**info,'evidence_hits':hits,'errors':errors,'skipped_resources':skips}
            wr.writerow({k:dump(v) if isinstance(v,(list,dict,bool)) else v for k,v in result.items()})
            count.update({'verified':int(verified),'classes':classes,'methods':methods,'class_bytes':budget,'with_classes':int(classes>0),
                          'with_hits':int(bool(hits)),'with_candidates':int(bool(candidates)),'with_direct':int(bool(direct)),
                          'runtime':int(bool(runtime)),'unknown':int(unknown),'recovered':int(unknown and bool(candidates)),
                          'recovered_direct':int(unknown and bool(direct)),'new':int(bool(info['new_candidates'])),
                          'agreement':int(bool(info['agrees_with_baseline'])),'preferred_agreement':int(info['agrees_with_preferred_image']),
                          'disjoint':int(info['disjoint_from_baseline']),'errors':int(bool(errors)),'skipped':int(bool(skips)),
                          'partial':int(status=='partial'),'unverified':int(not verified)})
            kinds.update({h['kind'] for h in hits if h['size'] in CANDIDATES})
            if unknown: new_sizes.update(candidates)
            if i%1000==0 or i==len(rows): print(f'{i:,}/{len(rows):,} | {i/max(time.monotonic()-t,1e-6):.1f} JARs/s',flush=True)
    tmp.replace(a.output)
    print('\nResults:')
    for key,label in [('verified','SHA-256 verified JARs'),('with_classes','JARs with parsed classes'),('classes','Classes parsed'),('methods','Methods scanned'),('class_bytes','Class bytes budgeted'),('with_hits','JARs with contextual dimensions (any size)'),('with_candidates','JARs with known candidate dimensions'),('with_direct','JARs with direct-context candidates'),('runtime','JARs with runtime canvas dimension calls'),('unknown','Previously unidentified JARs'),('recovered','Previously unidentified JARs with candidates'),('recovered_direct','Previously unidentified JARs with direct-context candidates'),('new','JARs with new candidate dimensions'),('agreement','JARs with at least one baseline agreement'),('preferred_agreement','JARs agreeing with preferred image'),('disjoint','JARs with disjoint baseline and bytecode candidates'),('errors','JARs with errors'),('skipped','JARs with skipped/capped classes'),('unverified','JARs not hash verified')]:
        print(f'{label}: {count[key]:,}')
    print('Known-candidate contexts (JAR counts; can overlap):')
    for k,v in kinds.most_common(): print(f'  {k}: {v:,}')
    print('Candidates among previously unidentified JARs (JAR counts; can overlap):')
    for k,v in new_sizes.most_common(): print(f'  {k}: {v:,}')
    print(f'Elapsed: {time.monotonic()-t:.2f}s\nCSV: {a.output}\nStatic context evidence only; no screen resolution is verified.')

if __name__=='__main__': main()
'''
)

# ==========================================================================
# scan_j2me_lightweight
# ==========================================================================
_EMBEDDED['scan_j2me_lightweight'] = (
r'''#!/usr/bin/env python3
"""Fast static evidence pass for J2ME JARs. Python 3.9+, standard library.
Keep scan_j2me_bytecode.py alongside this script (shared class reader helpers).
No Java execution, no JAR extraction, no verified display-size claims.
"""
import argparse, collections as C, csv, hashlib, io, json, re, struct, sys, time, zipfile, zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from scan_j2me_bytecode import Reader, ClassFile, decode, u2, CANVAS, LCD, CANDIDATES, axis_field

MIB=1024**2
KNOWN=set(CANDIDATES)
POS=re.compile(r'splash|loading|loadscreen|title|background|backgr|pozadie|pozad[ií]|hintergrund|fondo|fundo|arriere.plan|arrière.plan|(?:^|[/_.-])bg',re.I)
NEG=re.compile(r'font|sprite|texture|tile|icon|atlas|charset|cursor|button|sheet|(?:^|[/_. -])(?:map|scroll)(?:[\d/_. -]|$)',re.I)
SIZE=re.compile(r'(?<!\d)(\d{2,4})\s*[xX×]\s*(\d{2,4})(?!\d)')
HASH=re.compile(r'[0-9a-f]{64}')
PNG=b'\x89PNG\r\n\x1a\n'; IHDR=b'\x00\x00\x00\x0dIHDR'
# Deliberately small, auditable seed; only explicit model tokens are accepted.
MODELS={'nok_n70':'176x208','nokia_n70':'176x208','nokia n70':'176x208'}
FIELDS='path sha256 actual_sha256 baseline_status scan_status classes_parsed initializer_methods class_bytes resource_bytes runtime_references resolution_strings device_model_evidence initializer_pairs named_image_hits signatureless_png_hits hypothesis_sources supported_display_hypotheses tentative_display_hypotheses exact_supported_hypotheses near_supported_hypotheses new_supported_hypotheses previous_candidate_agreement flags errors skipped_resources'.split()

def dump(x):return json.dumps(x,ensure_ascii=True,separators=(',',':'))
def size(w,h):return f'{w}x{h}' if 64<=w<=1000 and 64<=h<=1000 else None

def targets(s):
    if s in KNOWN:return [s]
    w,h=map(int,s.split('x')); out=[]
    for t in KNOWN:
        tw,th=map(int,t.split('x'))
        if (w==tw and 0<th-h<=min(32,.2*th)) or (tw>th and h==th and 0<tw-w<=min(32,.2*tw)):
            out.append(t)
    return sorted(out)

class LightClass(ClassFile):
    """Read constant pool, hierarchy, fields, and only initializer Code bodies."""
    def __init__(self,data):
        r=Reader(data)
        if r.u4()!=0xcafebabe:raise ValueError('bad class magic')
        r.u2();r.u2();n=r.u2();self.cp=[None]*n;i=1
        while i<n:
            t=r.u1()
            if t==1:v=r.take(r.u2()).decode('utf-8','replace')
            elif t==3:v=int.from_bytes(r.take(4),'big',signed=True)
            elif t==4:v=r.take(4)
            elif t in (5,6):self.cp[i]=(t,r.take(8));i+=2;continue
            elif t in (7,8,16,19,20):v=r.u2()
            elif t in (9,10,11,12,17,18):v=(r.u2(),r.u2())
            elif t==15:v=(r.u1(),r.u2())
            else:raise ValueError(f'unknown constant pool tag {t}')
            self.cp[i]=(t,v);i+=1
        self.access=r.u2();self.name=self.cls(r.u2());sup=r.u2();self.super=self.cls(sup) if sup else ''
        self.interfaces=[self.cls(r.u2()) for _ in range(r.u2())];self.fields=[]
        for _ in range(r.u2()):
            access=r.u2();name=self.utf(r.u2());desc=self.utf(r.u2())
            for _ in range(r.u2()):
                attr=self.utf(r.u2());n=r.u4()
                if attr=='ConstantValue' and n==2 and desc=='I':
                    v=self.integer(r.u2())
                    if v is not None:self.fields.append((name,v,access))
                else:r.take(n)
        self.methods=[];self.declarations=[]
        for _ in range(r.u2()):
            access=r.u2();name=self.utf(r.u2());desc=self.utf(r.u2());self.declarations.append((name,desc))
            for _ in range(r.u2()):
                attr=self.utf(r.u2());n=r.u4();payload=r.take(n)
                if attr=='Code' and name in ('<init>','<clinit>'):
                    q=Reader(payload);q.u2();q.u2();code=q.take(q.u4());handlers=[]
                    for _ in range(q.u2()):handlers.append(struct.unpack('>HHHH',q.take(8))[2])
                    self.methods.append((access,name,desc,code,handlers))

def constant(c,op,b):
    if 2<=op<=8:return op-3
    if op in (0x10,0x11):return int.from_bytes(b,'big',signed=True)
    if op in (0x12,0x13):return c.integer(int.from_bytes(b,'big'))
    return None

def class_evidence(classes,errors):
    runtime=[];strings=[];pairs=[];num_init=0
    def is_canvas(name):
        seen=set()
        while name and name not in seen:
            if name in CANVAS:return True
            seen.add(name);name=classes[name].super if name in classes else ''
        return False
    def all_interfaces(name):
        seen=set();todo=[name];out=set()
        while todo:
            n=todo.pop()
            if n in seen or n not in classes:continue
            seen.add(n);c=classes[n];out.update(c.interfaces);todo.extend(c.interfaces+[c.super])
        return out
    # Interface references are relevant only when implemented by a known canvas subclass.
    canvas_interfaces=set().union(*(all_interfaces(n) for n in classes if is_canvas(n)))
    for c in classes.values():
        refs=set()
        for idx,entry in enumerate(c.cp):
            if not entry:continue
            try:
                t,v=entry
                if t==8:
                    s=c.utf(v)
                    for m in SIZE.finditer(s):
                        d=size(*map(int,m.groups()))
                        if d and targets(d):strings.append({'class':c.name,'value':s[:300],'size':d,'standalone':bool(SIZE.fullmatch(s.strip()))})
                elif t in (10,11):
                    owner,name,desc=c.ref(idx)
                    if desc=='()I' and name in ('getWidth','getHeight') and (is_canvas(owner) or owner in canvas_interfaces):
                        refs.add((owner,name,'canvas_interface_reference' if owner in canvas_interfaces and not is_canvas(owner) else 'canvas_method_reference'))
                    if owner==LCD+'Graphics' and desc=='()I' and name in ('getClipWidth','getClipHeight'):
                        refs.add((owner,name,'graphics_clip_reference'))
            except (ValueError,IndexError) as e:errors.append(f'{c.name}: constant pool: {e}')
        runtime.extend({'class':c.name,'owner':o,'api':n,'kind':k} for o,n,k in sorted(refs))
        if is_canvas(c.name) and ('sizeChanged','(II)V') in c.declarations:
            runtime.append({'class':c.name,'owner':c.name,'api':'sizeChanged','kind':'canvas_callback_declaration'})
        for _,m,desc,code,handlers in c.methods:
            num_init+=1
            try:
                ins,bounds=decode(code,handlers);prev=None
                for i,(pos,op,arg) in enumerate(ins):
                    if pos in bounds:prev=None
                    if op not in (0xb3,0xb5) or i<1:continue
                    val=constant(c,ins[i-1][1],ins[i-1][2]);owner,f,fd=c.ref(u2(arg,0))
                    if op==0xb5 and (i<2 or ins[i-2][1]!=0x2a or m!='<init>'):prev=None;continue
                    if fd!='I' or val is None or owner!=c.name:prev=None;continue
                    if prev and prev[0]==op and prev[1]!=f and i-prev[3]==(2 if op==0xb3 else 3):
                        _,pf,pv,pi,pp=prev; a,b=axis_field(pf),axis_field(f)
                        named=bool(a and b and a[0]==b[0] and a[1]!=b[1]);w,h=(val,pv) if named and a[1]=='h' else (pv,val)
                        d=size(w,h)
                        if d and targets(d):
                            context='named_fields' if named else 'canvas_initializer_pair' if is_canvas(c.name) else 'static_initializer_pair' if op==0xb3 else 'object_initializer_pair'
                            pairs.append({'class':c.name,'method':m,'descriptor':desc,'fields':[pf,f],'values':[pv,val],'size':d,'offset':pp,'kind':context,'initializer_start':pi<=12})
                    prev=(op,f,val,i,pos)
            except (ValueError,IndexError,struct.error) as e:errors.append(f'{c.name}.{m}: {e}')
        named=C.defaultdict(dict)
        for f,v,access in c.fields:
            a=axis_field(f)
            if a:named[a[0]][a[1]]=(f,v)
        for axes in named.values():
            if set(axes)=={'w','h'}:
                w,h=axes['w'],axes['h'];d=size(w[1],h[1])
                if d and targets(d):pairs.append({'class':c.name,'method':'ConstantValue','fields':[w[0],h[0]],'values':[w[1],h[1]],'size':d,'kind':'named_fields','initializer_start':True})
    # A static pair referenced together from a canvas is a better lead than an
    # arbitrary adjacent pair, but pool references alone do not prove rendering use.
    canvas_fields={}
    for c in classes.values():
        if not is_canvas(c.name):continue
        refs=set()
        for i,e in enumerate(c.cp):
            if e and e[0]==9:
                try:refs.add(c.ref(i))
                except (ValueError,IndexError):pass
        canvas_fields[c.name]=refs
    for x in pairs:
        if x['kind']=='static_initializer_pair' and x['initializer_start']:
            a,b=x['fields'];owner=x['class']
            x['referencing_canvas_classes']=sorted(n for n,refs in canvas_fields.items() if n!=owner and {(owner,a,'I'),(owner,b,'I')}<=refs)
    return runtime,strings,pairs,num_init

def png_header(data,p):
    if p+25>len(data) or data[p:p+8]!=IHDR:return None
    if zlib.crc32(data[p+4:p+21])!=int.from_bytes(data[p+21:p+25],'big'):return None
    w,h,depth,color,comp,filt,inter=struct.unpack_from('>IIBBBBB',data,p+8)
    if not (0<w<=32768 and 0<h<=32768) or depth not in {0:{1,2,4,8,16},2:{8,16},3:{1,2,4,8},4:{8,16},6:{8,16}}.get(color,set()) or comp or filt or inter not in (0,1):return None
    return w,h

def manifest_models(data,models):
    text=data.decode('utf-8','replace').replace('\r\n','\n').replace('\n ','');out=[]
    for line in text.splitlines():
        key,sep,val=line.partition(':')
        if not sep:continue
        for model,d in models.items():
            if re.search(r'(?<![\w])'+re.escape(model)+r'(?![\w])',val,re.I):out.append({'attribute':key,'value':val.strip()[:300],'model':model,'size':d})
    return out

def scan(task):
    root,row,models,resources=task;actual='';classes={};errors=[];skipped=[];hidden=[];named=[];device=[];cb=rb=0;runtime=[];strings=[];pairs=[];ninit=0
    try:
        p=(root/row['path']).resolve()
        if not p.is_relative_to(root):raise ValueError('path outside root')
        if p.stat().st_size>64*MIB:raise ValueError('JAR exceeds 64 MiB')
        data=p.read_bytes();actual=hashlib.sha256(data).hexdigest()
        if actual!=row['sha256']:raise ValueError('SHA-256 mismatch; not scanned')
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for e in z.infolist():
                if e.is_dir():continue
                name=e.filename;lower=name.lower();isc=lower.endswith('.class');ism=lower=='meta-inf/manifest.mf';isnamed=bool(POS.search(name) and not NEG.search(name))
                if not (isc or ism or isnamed or (resources and not lower.startswith('meta-inf/') and not lower.endswith(('.png','.gif','.jpeg','.jpg','.jpe')))):continue
                limit=4*MIB if isc else 1*MIB if ism else 16*MIB
                if e.file_size>limit or (cb+e.file_size>32*MIB if isc else rb+e.file_size>64*MIB):skipped.append(name);continue
                try:
                    if isc:cb+=e.file_size
                    else:rb+=e.file_size
                    with z.open(e) as f:raw=f.read(limit+1)
                    if len(raw)>limit:raise ValueError('entry exceeds limit')
                    if isc:
                        c=LightClass(raw)
                        if c.name in classes:raise ValueError('duplicate class name')
                        classes[c.name]=c;continue
                    if ism:device.extend(manifest_models(raw,models));continue
                    if isnamed and raw.startswith(PNG):
                        h=png_header(raw,8)
                        if h and size(*h) and targets(size(*h)):named.append({'resource':name,'size':size(*h)})
                    if resources:
                        start=0
                        while True:
                            k=raw.find(IHDR,start)
                            if k<0:break
                            start=k+8
                            if k>=8 and raw[k-8:k]==PNG:continue
                            h=png_header(raw,k)
                            if h:
                                if len(hidden)>=10000:skipped.append(name+' (header cap)');break
                                hidden.append({'resource':name,'offset':k,'width':h[0],'height':h[1]})
                except Exception as ex:errors.append(f'{name}: {type(ex).__name__}: {ex}')
        runtime,strings,pairs,ninit=class_evidence(classes,errors)
    except Exception as ex:errors.append(f'{type(ex).__name__}: {ex}')
    # Unnamed adjacent constant pairs are hypotheses only, even when inside a canvas.
    # Standalone dimension strings and named images also remain tentative alone.
    # Supported = explicit model/named fields OR agreement between distinct kinds of evidence.
    sources=C.defaultdict(set);exact=set();near=set()
    def add(d,k):
        for t in targets(d):sources[t].add(k);(exact if t==d else near).add(t)
    for x in device:add(x['size'],'model_token')
    for x in strings:
        if x['standalone']:add(x['size'],'dimension_string')
    for x in pairs:
        if x['kind']=='named_fields' or (x['initializer_start'] and x['kind'] in ('canvas_initializer_pair','static_initializer_pair')):
            add(x['size'],x['kind'])
            if x.get('referencing_canvas_classes'):add(x['size'],'canvas_field_pair_reference')
    for x in named:add(x['size'],'named_image')
    for x in hidden:
        d=size(x['width'],x['height'])
        if d:add(d,'signatureless_png')
    supported={t for t,ss in sources.items() if ss & {'model_token','named_fields'} or len(ss)>=2 and bool(ss & {'dimension_string','canvas_initializer_pair','static_initializer_pair','named_image'})}
    tentative=set(sources)-supported
    prior=set(json.loads(row.get('exact_display_candidates') or '[]'))|set(json.loads(row.get('near_display_candidates') or '[]'))
    if 'v3_status' not in row:
        prior.update(json.loads(row.get('ranked_image_candidates') or '[]'))
        prior.update(x['size'] for x in json.loads(row.get('manifest_evidence') or '[]'))
        prior.update(json.loads(row.get('filename_dimensions') or '[]'));prior.update(json.loads(row.get('directory_dimensions') or '[]'))
    flags=[]
    if len(supported)>1:flags.append('multiple_supported_hypotheses')
    if prior and supported and not prior&supported:flags.append('disjoint_baseline_supported')
    if any(x['kind']=='graphics_clip_reference' for x in runtime):flags.append('clip_dimensions_not_canvas_dimensions')
    if any(x['kind']=='canvas_interface_reference' for x in runtime):flags.append('canvas_interface_reference')
    status='unverified' if actual!=row['sha256'] else 'partial' if errors or skipped else 'ok'
    return dict(path=row['path'],sha256=row['sha256'],actual_sha256=actual,baseline_status=row.get('v3_status',row.get('status','')),scan_status=status,classes_parsed=len(classes),initializer_methods=ninit,class_bytes=cb,resource_bytes=rb,runtime_references=dump(runtime),resolution_strings=dump(strings),device_model_evidence=dump(device),initializer_pairs=dump(pairs),named_image_hits=dump(named),signatureless_png_hits=dump(hidden),hypothesis_sources=dump({t:sorted(ss) for t,ss in sorted(sources.items())}),supported_display_hypotheses=dump(sorted(supported)),tentative_display_hypotheses=dump(sorted(tentative)),exact_supported_hypotheses=dump(sorted(supported&exact)),near_supported_hypotheses=dump(sorted(supported&near-exact)),new_supported_hypotheses=dump(sorted(supported-prior)),previous_candidate_agreement=dump(sorted(supported&prior)),flags=dump(flags),errors=dump(errors),skipped_resources=dump(skipped))

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('root',type=Path);ap.add_argument('baseline',type=Path);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--mode',choices=['all','unresolved','unknown'],default='all');ap.add_argument('--workers',type=int,default=1);ap.add_argument('--limit',type=int);ap.add_argument('--class-only',action='store_true',help='Skip signatureless-resource search (named images and manifest still checked)');ap.add_argument('--model-map',type=Path,help='JSON object mapping explicit device tokens to known resolutions');a=ap.parse_args()
    root=a.root.resolve();models=dict(MODELS)
    if not root.is_dir() or a.workers<1 or (a.limit is not None and a.limit<1):ap.error('invalid root, worker count or limit')
    if a.model_map:
        extra=json.loads(a.model_map.read_text(encoding='utf-8'))
        if not isinstance(extra,dict) or any(not isinstance(k,str) or not k.strip() or v not in KNOWN for k,v in extra.items()):ap.error('invalid model map')
        models.update(extra)
    csv.field_size_limit(sys.maxsize);a.output.parent.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter();stats=C.Counter();gains=C.Counter();seen=set();total=0
    def jobs():
        nonlocal total
        with a.baseline.open(encoding='utf-8-sig',newline='') as f:
            r=csv.DictReader(f)
            if not {'path','sha256'}<=set(r.fieldnames or []):raise ValueError('baseline requires path and sha256')
            if a.mode!='all' and not {'v3_status','status'} & set(r.fieldnames):raise ValueError('filtered modes require V2 or V3 baseline')
            for row in r:
                h=row['sha256']
                if not HASH.fullmatch(h) or h in seen:raise ValueError('invalid or duplicate SHA-256 in baseline')
                seen.add(h)
                status=row.get('v3_status',row.get('status',''))
                if a.mode=='unknown' and status!='no_candidate':continue
                if a.mode=='unresolved' and status not in ('no_candidate','runtime_calls_only'):continue
                if a.limit is not None and total>=a.limit:break
                total+=1;yield root,row,models,not a.class_only
    def consume(results,writer,f):
        for r in results:
            writer.writerow(r);stats['JARs scanned']+=1;stats['SHA-256 verified']+=r['sha256']==r['actual_sha256'];stats['JARs with errors']+=bool(json.loads(r['errors']));stats['JARs with skipped resources']+=bool(json.loads(r['skipped_resources']))
            for key,label in [('runtime_references','runtime references'),('resolution_strings','dimension strings'),('initializer_pairs','initializer pairs'),('device_model_evidence','device tokens'),('named_image_hits','named images'),('signatureless_png_hits','signatureless PNG headers'),('supported_display_hypotheses','supported hypotheses'),('tentative_display_hypotheses','tentative hypotheses')]:stats['JARs with '+label]+=bool(json.loads(r[key]))
            stats['Signatureless PNG headers']+=len(json.loads(r['signatureless_png_hits']))
            if r['baseline_status'] in ('no_candidate','runtime_calls_only'):
                stats['Previously without display candidates']+=1
                s=json.loads(r['supported_display_hypotheses']);stats['Previously without display candidates, now supported']+=bool(s);stats['Previously without display candidates, tentative only']+=not s and bool(json.loads(r['tentative_display_hypotheses']));gains.update(s)
            n=stats['JARs scanned']
            if n%1000==0:f.flush();print(f'{n:,} | {n/max(.001,time.perf_counter()-start):.1f} JARs/s',flush=True)
    from itertools import islice
    with a.output.open('x',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader();job=jobs()
        if a.workers==1:consume(map(scan,job),writer,f)
        else:
            with ProcessPoolExecutor(max_workers=a.workers) as pool:
                while True:
                    batch=list(islice(job,256))
                    if not batch:break
                    consume(pool.map(scan,batch,chunksize=8),writer,f);f.flush()
    for k,v in stats.items():print(f'{k}: {v:,}')
    print('New supported hypotheses among previously unresolved (can overlap):')
    for k,v in gains.most_common():print(f'  {k}: {v:,}')
    elapsed=time.perf_counter()-start;print(f'Elapsed: {elapsed:.2f}s | {total/max(.001,elapsed):.1f} JARs/s\nCSV: {a.output}')
    print('All results are static hypotheses. References are not proof of calls or adaptive compatibility.')
if __name__=='__main__':main()
'''
)

# ==========================================================================
# interpret_j2me_resolution_v2
# ==========================================================================
_EMBEDDED['interpret_j2me_resolution_v2'] = (
r'''#!/usr/bin/env python3
"""Rank J2ME screen-size evidence by largest plausible image, not frequency.
Reads phase-1 raw CSV and optionally phase-3 packed-resource CSV. No JAR access.
All results are hypotheses, not verified device or canvas resolutions.
"""
import argparse
import collections
import csv
import json
import re
import sys
from pathlib import Path

CANDIDATES = set(''' "'''" r'''96x64 96x65 96x96 101x80 104x80 120x160 128x96 128x128
128x160 130x130 132x176 160x128 176x208 176x220 208x208 208x176 220x176
240x320 320x240 240x400 400x240 240x432 432x240 320x480 480x320 352x416
416x352 360x640 640x360 480x800 800x480''' "'''" r'''.split())
POSITIVE = re.compile(r'(?:splash|loading|loadscreen|title|background|backgr|(?:^|[/_.-])bg|logo|screen)', re.I)
NEGATIVE = re.compile(r'(?:font|sprite|texture|tile|icon|atlas|charset|cursor|button|sheet|(?:^|[/_. -])(?:map|scroll)(?:[\d/_. -]|$))', re.I)
ROLES = {'semc-screen-size':'declared_screen',
         'nokia-midlet-original-display-size':'original',
         'nokia-midlet-target-display-size':'target',
         'lge-midlet-display-original-size':'original',
         'midxlet-application-resolution':'declared_screen'}
PAIRS = [('forcescreenwidth','forcescreenheight','forced'),
         ('meat-display-width','meat-display-height','declared_display')]
RAW_FIELDS = {'path','sha256','manifest_attributes','filename_dimensions','directory_dimensions','image_dimensions','errors'}
PACKED_FIELDS = {'path','sha256','actual_sha256','image_hits','errors','skipped_resources'}


def dump(v): return json.dumps(v,ensure_ascii=False,separators=(',',':'))
def load(row,key,default): return json.loads(row[key]) if row.get(key) else default

def size(w,h):
    w,h=int(w),int(h)
    return f'{w}x{h}' if w>0 and h>0 else None

def parse_size(v):
    m=re.fullmatch(r'\s*(\d+)\s*[,xX×]\s*(\d+)\s*',str(v))
    return size(*m.groups()) if m else None

def area(d):
    w,h=map(int,d.split('x')); return w*h

def ranked(values): return sorted(values,key=lambda d:(-area(d),d))
def largest(values):
    order=ranked(values)
    return [d for d in order if area(d)==area(order[0])] if order else []

def empty_evidence():
    return {'count':0,'named':0,'excluded':0,'named_files':[],
            'ordinary_count':0,'packed_count':0,'usable_count':0,
            'usable_files':[], 'excluded_files':[]}


def interpret(row, packed=None, packed_requested=False, candidates=CANDIDATES):
    attrs=load(row,'manifest_attributes',{})
    lower={k.lower():(k,v) for k,v in attrs.items()}
    manifest=[]
    for k,role in ROLES.items():
        if k in lower:
            attr,v=lower[k]; d=parse_size(v)
            if d: manifest.append({'attribute':attr,'role':role,'size':d})
    for wk,hk,role in PAIRS:
        if wk in lower and hk in lower:
            w,h=lower[wk],lower[hk]; d=parse_size(f'{w[1]}x{h[1]}')
            if d: manifest.append({'attribute':[w[0],h[0]],'role':role,'size':d})
    filename=load(row,'filename_dimensions',[]); directory=load(row,'directory_dimensions',[])
    declared={m['size'] for m in manifest}; paths=set(filename)|set(directory); direct=declared|paths
    flags=[]; images=collections.defaultdict(empty_evidence)
    all_dims=set(); filtered_dims=set()

    def add(name,w,h,source,semantic_name=True):
        d=size(w,h)
        if not d: return
        all_dims.add(d)
        excluded=semantic_name and bool(NEGATIVE.search(name))
        named=semantic_name and not excluded and bool(POSITIVE.search(name))
        if not excluded: filtered_dims.add(d)
        if d not in candidates: return
        e=images[d]; e['count']+=1; e[source+'_count']+=1
        if excluded:
            e['excluded']+=1; e['excluded_files'].append(name)
        else:
            e['usable_count']+=1; e['usable_files'].append(name)
            if named: e['named']+=1; e['named_files'].append(name)

    for name,w,h in load(row,'image_dimensions',[]): add(name,w,h,'ordinary')
    packed_status='not_requested'; packed_hits=0
    if packed_requested:
        if packed is None:
            packed_status='missing'; flags.append('packed_row_missing')
        elif not row.get('sha256') or packed['actual_sha256']!=row['sha256']:
            packed_status='hash_mismatch_or_unverified'; flags.append('packed_hash_unverified')
        else:
            packed_status='matched'
            hits=load(packed,'image_hits',[]); packed_hits=len(hits)
            seen=set()
            for hit in hits:
                key=(hit['resource'],hit['offset'],hit['width'],hit['height'])
                if key in seen: continue
                seen.add(key)
                # A container's name does not identify each image inside it.
                # Do not infer positive/negative asset semantics from packed names.
                add(f"{hit['resource']}@{hit['offset']}",hit['width'],hit['height'],'packed',False)
        if packed is not None:
            if load(packed,'errors',[]): flags.append('packed_scan_errors')
            if load(packed,'skipped_resources',[]): flags.append('packed_resources_skipped')

    usable={d for d,e in images.items() if e['usable_count']}
    # Only named conventional assets can support the strong tier. Repeated
    # packed images alone do not count as strong independent evidence.
    strong={d for d in usable if images[d]['named']>=2 or
            (images[d]['named']>=1 and images[d]['ordinary_count']-images[d]['excluded']>=2)}
    moderate={d for d in usable if images[d]['named']>=1 or images[d]['usable_count']>=2}
    top=largest(usable); primary=top[0] if len(top)==1 else ''
    top_tier=('strong' if primary in strong else 'moderate' if primary in moderate else 'weak') if primary else ('ambiguous' if top else 'none')
    if len(top)>1: flags.append('largest_candidate_area_tie')
    if len(strong)>1: flags.append('multiple_strong_image_candidates')
    if top and strong-set(top): flags.append('smaller_strong_image_candidate')
    if len(usable)>1: flags.append('multiple_usable_image_candidates')
    if images and not usable: flags.append('only_excluded_image_candidates')
    if declared and paths and declared.isdisjoint(paths): flags.append('manifest_path_disagreement')
    if direct and top and direct.isdisjoint(top): flags.append('largest_image_metadata_disagreement')
    if direct and strong and direct.isdisjoint(strong): flags.append('metadata_image_disagreement')
    elif direct and strong-direct: flags.append('additional_image_candidates')
    if len(direct)>1: flags.append('multiple_metadata_sizes')
    if load(row,'errors',[]): flags.append('scan_errors')
    if not row.get('sha256'): flags.append('missing_sha256')
    if direct: status='metadata_present'
    elif top_tier=='strong': status='strong_image_evidence_only'
    elif top_tier=='moderate': status='moderate_image_evidence_only'
    elif top_tier=='weak': status='weak_image_evidence_only'
    elif top_tier=='ambiguous': status='ambiguous_largest_image'
    else: status='no_candidate'
    return {'path':row['path'],'sha256':row.get('sha256',''),'status':status,
        'preferred_image_resolution':primary,'preferred_image_evidence_tier':top_tier,
        'largest_plausible_image_dimensions':dump(top),
        'largest_raw_image_dimensions':dump(largest(all_dims)),
        'largest_nonexcluded_image_dimensions':dump(largest(filtered_dims)),
        'ranked_image_candidates':dump(ranked(usable)),
        'manifest_evidence':dump(manifest),'filename_dimensions':dump(filename),
        'directory_dimensions':dump(directory),'image_evidence':dump(dict(images)),
        'strong_image_candidates':dump(ranked(strong)),
        'moderate_or_strong_image_candidates':dump(ranked(moderate)),
        'packed_status':packed_status,'packed_header_hits':packed_hits,'flags':dump(flags)}


def validate(reader,required,label):
    missing=required-set(reader.fieldnames or [])
    if missing: raise ValueError(f'{label} missing CSV columns: {", ".join(sorted(missing))}')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path,help='original raw evidence CSV (not interpreted CSV)')
    p.add_argument('--packed',type=Path,help='optional packed-resource scan CSV')
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--extra-resolution',action='append',default=[],help='extra WxH candidate, repeatable')
    a=p.parse_args(); csv.field_size_limit(sys.maxsize)
    candidates=set(CANDIDATES)
    for v in a.extra_resolution:
        d=parse_size(v)
        if not d: p.error(f'invalid extra resolution: {v}')
        candidates.add(d)
    if any(a.output.resolve()==x.resolve() for x in (a.input,a.packed) if x): p.error('output must differ from inputs')
    packed_rows={}
    if a.packed:
        with a.packed.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f); validate(reader,PACKED_FIELDS,'packed')
            for r in reader:
                key=(r['path'],r['sha256'])
                if key in packed_rows: raise ValueError(f'duplicate packed row: {key}')
                packed_rows[key]=r
    stats=collections.Counter(); tiers=collections.Counter(); flags=collections.Counter(); sizes=collections.Counter(); packed_stats=collections.Counter()
    seen_packed=set()
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.input.open(encoding='utf-8-sig',newline='') as src:
        reader=csv.DictReader(src); validate(reader,RAW_FIELDS,'raw input')
        with a.output.open('x',encoding='utf-8',newline='') as dst:
            writer=None
            for row in reader:
                key=(row['path'],row['sha256']); packed=packed_rows.get(key)
                if packed is not None: seen_packed.add(key)
                r=interpret(row,packed,a.packed is not None,candidates)
                if writer is None:
                    writer=csv.DictWriter(dst,fieldnames=list(r)); writer.writeheader()
                writer.writerow(r); stats[r['status']]+=1; tiers[r['preferred_image_evidence_tier']]+=1
                flags.update(json.loads(r['flags'])); packed_stats[r['packed_status']]+=1
                if r['preferred_image_resolution']: sizes[r['preferred_image_resolution']]+=1
    total=sum(stats.values()); print(f'Rows: {total:,}')
    for k,v in stats.most_common(): print(f'{k}: {v:,} ({100*v/total:.2f}%)')
    print(f'\nLargest plausible image selected: {sum(sizes.values()):,}/{total:,}')
    print('Preferred image evidence tiers (including rows with metadata):')
    for k,v in tiers.most_common(): print(f'  {k}: {v:,}')
    print('Most frequent preferred image resolutions:')
    for k,v in sizes.most_common(20): print(f'  {k}: {v:,}')
    print('Flags (can overlap):')
    for k,v in flags.most_common(): print(f'  {k}: {v:,}')
    if a.packed:
        print('Packed merge:')
        for k,v in packed_stats.most_common(): print(f'  {k}: {v:,}')
        print(f'  unused packed rows: {len(packed_rows)-len(seen_packed):,}')
    print(f'CSV: {a.output}\nLargest plausible image is a hypothesis, not a verified resolution. Metadata is kept separately.')

if __name__=='__main__': main()
'''
)

# ==========================================================================
# interpret_j2me_resolution_v3
# ==========================================================================
_EMBEDDED['interpret_j2me_resolution_v3'] = (
r'''#!/usr/bin/env python3
"""Combine V2, raw images, and static bytecode; optionally use packed image headers.
No JAR access. All display candidates are hypotheses. Runtime API calls are not
proof of adaptive layout. Requires Python 3.9+; standard library only.
"""
import argparse
import collections as C
import csv
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

KNOWN = set(''' "'''" r'''96x64 96x65 96x96 101x80 104x80 120x160 128x96 128x128
128x160 130x130 132x176 160x128 176x208 176x220 208x208 208x176 220x176
240x320 320x240 240x400 400x240 240x432 432x240 320x480 480x320 352x416
416x352 360x640 640x360 480x800 800x480''' "'''" r'''.split())
NEG = re.compile(r'font|sprite|texture|tile|icon|atlas|charset|cursor|button|sheet|(?:^|[/_. -])(?:map|scroll)(?:[\d/_. -]|$)',re.I)
POS = re.compile(r'splash|loading|loadscreen|title|background|backgr|(?:^|[/_.-])bg',re.I)
DIRECT = {'origin_set_clip','image_buffer','named_dimension_fields'}
DRAW = DIRECT | {'origin_fill_rect','origin_clip_rect','origin_draw_rect'}
BASE = {'path','sha256','status','preferred_image_resolution','ranked_image_candidates','manifest_evidence','filename_dimensions','directory_dimensions','flags','largest_plausible_image_dimensions'}
RAW = {'path','sha256','image_dimensions'}
BYTE = {'path','sha256','actual_sha256','scan_status','bytecode_candidates','direct_context_candidates','evidence_hits','runtime_dimension_calls','errors','skipped_resources'}
PACK = {'path','sha256','actual_sha256','image_hits','errors','skipped_resources'}

def load(r,k,default): return json.loads(r[k]) if r and r.get(k) else default
def dump(x): return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def dims(s):
    if not isinstance(s,str) or not re.fullmatch(r'[1-9]\d*x[1-9]\d*',s): raise ValueError(f'Invalid dimensions: {s!r}')
    return tuple(map(int,s.split('x')))
def area(s):
    w,h=dims(s); return w*h
def ranked(seq): return sorted(set(seq),key=lambda s:(-area(s),s))
def largest(seq):
    a=ranked(seq); return [s for s in a if area(s)==area(a[0])] if a else []
def valid_hash(s): return bool(re.fullmatch(r'[0-9a-fA-F]{64}',s or ''))

def near_targets(s,known,max_gap=32,max_fraction=.20):
    """Same width, shorter height; or same height, shorter landscape width.
    No scaling, stretching, rounding, or exact-size remapping.
    Return all possible displays, never nearest-only.
    """
    w,h=dims(s)
    if s in known or min(w,h)<64: return []
    out=[]
    for t in known:
        tw,th=dims(t)
        if w==tw and 0<th-h<=max_gap and (th-h)/th<=max_fraction:
            out.append(t)
        elif tw>th and h==th and 0<tw-w<=max_gap and (tw-w)/tw<=max_fraction:
            out.append(t)
    return ranked(out)

def verified(r,key): return bool(r and valid_hash(key) and r['actual_sha256'].lower()==key.lower())

def evaluate(b,raw,bc,pk,known=KNOWN,max_gap=32,max_fraction=.20,packed_requested=False):
    flags=set(load(b,'flags',[])); sha=b['sha256']
    metadata={m['size'] for m in load(b,'manifest_evidence',[])} | set(load(b,'filename_dimensions',[])) | set(load(b,'directory_dimensions',[]))
    images=set(load(b,'ranked_image_candidates',[])); pref=b['preferred_image_resolution']
    if pref and pref not in images: raise ValueError('V2 preferred image absent from candidate list')
    b_ok=verified(bc,sha) and bc['scan_status'] in {'ok','partial','no_classes'}
    p_ok=verified(pk,sha)
    if bc is None: byte_status='not_scanned'
    elif not b_ok: byte_status='unverified'; flags.add('bytecode_unverified')
    else:
        byte_status=bc['scan_status']
        if byte_status=='partial' or load(bc,'errors',[]) or load(bc,'skipped_resources',[]): flags.add('bytecode_partial')
    if packed_requested and not p_ok: flags.add('packed_near_missing_or_unverified')
    if p_ok and (load(pk,'errors',[]) or load(pk,'skipped_resources',[])): flags.add('packed_near_partial')
    byte=set(load(bc,'bytecode_candidates',[])) if b_ok else set()
    direct=set(load(bc,'direct_context_candidates',[])) if b_ok else set()
    runtime=load(bc,'runtime_dimension_calls',{}) if b_ok else {}
    both=bool(runtime.get('getWidth',0) and runtime.get('getHeight',0))
    hits=load(bc,'evidence_hits',[]) if b_ok else []
    # Preserve every plausible near-size evidence group; weak, isolated drawing
    # rectangles and generic packed assets cannot nominate a display alone.
    groups={}
    def group(s):
        if s not in groups:
            ts=near_targets(s,known,max_gap,max_fraction)
            if not ts: return None
            groups[s]={'possible_displays':ts,'named_images':set(),'packed_headers':0,'ordinary_images':0,'contexts':C.Counter(),'methods':set(),'sites':set()}
        return groups[s]
    for name,w,h in load(raw,'image_dimensions',[]):
        if NEG.search(name): continue
        g=group(f'{w}x{h}')
        if g is None: continue
        g['ordinary_images']+=1
        if POS.search(name): g['named_images'].add(name)
    if p_ok:
        seen=set()
        for hit in load(pk,'image_hits',[]):
            key=(hit['resource'],hit['offset'],hit['width'],hit['height'])
            if key in seen: continue
            seen.add(key); g=group(f"{hit['width']}x{hit['height']}")
            if g is not None: g['packed_headers']+=1
    for hit in hits:
        if hit['kind'] not in DRAW: continue
        g=group(hit['size'])
        if g is None: continue
        method=(hit['class'],hit['method'],hit.get('descriptor',''))
        site=method+(hit['offset'],hit['kind'])
        if site in g['sites']: continue
        g['sites'].add(site); g['contexts'][hit['kind']]+=1; g['methods'].add(method)
    eligible={}; qualified_code=set(); qualified_image=set()
    for s,g in groups.items():
        k=g['contexts']; total=sum(k.values()); direct_count=sum(k[x] for x in DIRECT)
        code=direct_count>=2 and (len(g['methods'])>=2 or len(k)>=2 or direct_count>=5) and total>=3
        # A named full-screen-like asset is useful, but remains an inference.
        named=bool(g['named_images'])
        if code: qualified_code.add(s)
        if named: qualified_image.add(s)
        if code or named:
            eligible[s]={'possible_displays':g['possible_displays'],'named_images':sorted(g['named_images']),
                'ordinary_images':g['ordinary_images'],'packed_headers':g['packed_headers'],
                'contexts':dict(k),'distinct_methods':len(g['methods']), 'qualifying_sources':(['bytecode'] if code else [])+(['named_image'] if named else [])}
    # Prefer largest qualifying drawing size within each source, retaining ties.
    top_code=largest(qualified_code); top_image=largest(qualified_image)
    nc={t for s in top_code for t in eligible[s]['possible_displays']}
    ni={t for s in top_image for t in eligible[s]['possible_displays']}
    near=nc|ni
    if nc and ni and not nc&ni: flags.add('near_sources_disagree')
    if len(near)>1: flags.add('multiple_near_displays')
    exact=metadata|images|byte
    # Do not let a near-size hypothesis replace any existing exact candidate.
    # V2 graphics preference stays intact in the original columns.
    preferred=''; reason=''; tier='none'
    if exact:
        if len(metadata)>1:
            reason='multiple_metadata_sizes'; tier='ambiguous'
        elif metadata:
            d=next(iter(metadata))
            if (pref and pref!=d) or (byte and d not in byte) or (images and d not in images):
                reason='metadata_other_evidence_disagreement'; tier='ambiguous'
            else: preferred=d; reason='metadata'; tier='corroborated_exact' if d in images|byte else 'metadata_only'
        elif images:
            if pref:
                if byte and pref not in byte:
                    reason='preferred_image_bytecode_disagreement'; tier='ambiguous'
                else: preferred=pref; reason='largest_plausible_image'; tier='corroborated_exact' if pref in byte else 'image_only'
            else:
                shared=set(load(b,'largest_plausible_image_dimensions',[]))&byte
                if len(shared)==1:
                    preferred=next(iter(shared)); reason='bytecode_resolves_image_tie'; tier='corroborated_exact'
                else: reason='image_tie'; tier='ambiguous'
        else:
            pool=direct or byte
            if len(pool)==1: preferred=next(iter(pool)); reason='unique_direct_bytecode' if direct else 'unique_bytecode'; tier='bytecode_only'
            else: reason='multiple_bytecode_candidates'; tier='ambiguous'
        status='exact_candidate'
    elif near:
        status='near_candidate'; tier='inferred_near'
        pool=nc&ni if nc and ni and nc&ni else near
        if len(pool)==1: preferred=next(iter(pool)); reason='near_sources_agree' if nc and ni else 'unique_near_display'
        else: reason='multiple_near_displays'; tier='ambiguous'
    elif runtime:
        status='runtime_calls_only'; reason='both_canvas_axes' if both else 'one_canvas_axis'
    else:
        status='no_candidate'; reason='no_qualifying_evidence'
    if tier=='ambiguous': flags.add('v3_preference_ambiguous')
    if byte and (metadata|images) and not byte&(metadata|images): flags.add('exact_sources_disagree')
    if exact and near and not exact&near: flags.add('near_exact_disagreement')
    if both: flags.add('runtime_both_axes')
    return dict(v3_status=status,preferred_display_candidate=preferred,v3_evidence_tier=tier,v3_selection_reason=reason,
        exact_display_candidates=dump(ranked(exact)),bytecode_scan_status=byte_status,bytecode_exact_candidates=dump(ranked(byte)),
        bytecode_direct_candidates=dump(ranked(direct)),runtime_dimension_calls=dump(runtime),runtime_both_axes=str(both).lower(),
        near_display_candidates=dump(ranked(near)),near_code_drawing_dimensions=dump(top_code),near_image_dimensions=dump(top_image),
        near_evidence=dump({s:eligible[s] for s in ranked(eligible)}),v3_flags=dump(sorted(flags)))

FIELDS=['v3_status','preferred_display_candidate','v3_evidence_tier','v3_selection_reason','exact_display_candidates','bytecode_scan_status','bytecode_exact_candidates','bytecode_direct_candidates','runtime_dimension_calls','runtime_both_axes','near_display_candidates','near_code_drawing_dimensions','near_image_dimensions','near_evidence','v3_flags']

def reader(f,required,label):
    r=csv.DictReader(f); missing=required-set(r.fieldnames or [])
    if missing: raise ValueError(f'{label}: missing columns {sorted(missing)}')
    return r

def index(db,table,path,required):
    db.execute(f'CREATE TABLE {table} (path TEXT, sha TEXT, data TEXT, used INTEGER DEFAULT 0, PRIMARY KEY(path,sha)) WITHOUT ROWID')
    if path is None: return
    with path.open(encoding='utf-8-sig',newline='') as f:
        r=reader(f,required,table)
        def rows():
            for row in r:
                # Only retain the fields V3 needs, not the entire original CSV.
                yield row['path'],row['sha256'],dump({k:row[k] for k in required})
        try: db.executemany(f'INSERT INTO {table}(path,sha,data) VALUES(?,?,?)',rows())
        except sqlite3.IntegrityError as e: raise ValueError(f'{table}: duplicate path/SHA-256 row') from e
    db.commit()

def lookup(db,table,key):
    row=db.execute(f'SELECT data,used FROM {table} WHERE path=? AND sha=?',key).fetchone()
    if row is None: return None
    if row[1]: raise ValueError(f'duplicate baseline row: {key}')
    db.execute(f'UPDATE {table} SET used=1 WHERE path=? AND sha=?',key)
    return json.loads(row[0])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('baseline',type=Path,help='combined V2 CSV')
    p.add_argument('--raw',type=Path,required=True,help='original scan CSV')
    p.add_argument('--bytecode',type=Path,required=True,help='bytecode CSV, complete or filtered')
    p.add_argument('--packed',type=Path,help='optional packed-resource CSV for additional near-size evidence')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--max-gap',type=int,default=32,help='maximum reserved pixels (default 32)')
    p.add_argument('--max-fraction',type=float,default=.20,help='maximum reserved fraction of display axis (default .20)')
    p.add_argument('--extra-resolution',action='append',default=[])
    a=p.parse_args(); csv.field_size_limit(sys.maxsize)
    if not 1<=a.max_gap<=100 or not 0<a.max_fraction<=.5: p.error('invalid near-size thresholds')
    if a.output.exists(): p.error('output already exists; choose a new filename')
    known=KNOWN|set(a.extra_resolution)
    for s in known: dims(s)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    counts=C.Counter(); flags=C.Counter(); prefs=C.Counter(); tiers=C.Counter(); moves=C.Counter(); coverage=C.Counter(); total=0
    # Disk-backed merge avoids holding the full-archive bytecode/packed CSVs in RAM.
    # Temporary database and atomic output are on the output filesystem.
    with tempfile.TemporaryDirectory(prefix='.v3-work-',dir=a.output.parent) as tmp:
        db=sqlite3.connect(str(Path(tmp)/'merge.sqlite'))
        try:
            for table,path,req in [('raw',a.raw,RAW),('bytecode',a.bytecode,BYTE),('packed',a.packed,PACK)]:
                if path: print(f'Indexing {table}: {path}',flush=True)
                index(db,table,path,req)
            out=Path(tmp)/'output.csv'
            with a.baseline.open(encoding='utf-8-sig',newline='') as f,out.open('w',encoding='utf-8',newline='') as dst:
                r=reader(f,BASE,'baseline'); cols=list(r.fieldnames)
                if set(cols)&set(FIELDS): raise ValueError('baseline already contains V3 columns')
                wr=csv.DictWriter(dst,fieldnames=cols+FIELDS); wr.writeheader()
                for b in r:
                    key=(b['path'],b['sha256']); raw=lookup(db,'raw',key)
                    if raw is None: raise ValueError(f'missing raw row for {key}')
                    bc=lookup(db,'bytecode',key); pk=lookup(db,'packed',key)
                    v=evaluate(b,raw,bc,pk,known,a.max_gap,a.max_fraction,a.packed is not None)
                    wr.writerow({**b,**v}); total+=1; status=v['v3_status']; counts[status]+=1
                    tiers[v['v3_evidence_tier']]+=1; flags.update(json.loads(v['v3_flags']))
                    if v['preferred_display_candidate']: prefs[v['preferred_display_candidate']]+=1
                    if b['status']=='no_candidate' and not json.loads(v['bytecode_exact_candidates']): moves[status]+=1
                    coverage[v['bytecode_scan_status']]+=1
                    if total%10000==0: print(f'Interpreted {total:,} rows',flush=True); db.commit()
            if not total: raise ValueError('empty baseline')
            for table in ('raw','bytecode','packed'):
                n=db.execute(f'SELECT COUNT(*) FROM {table} WHERE used=0').fetchone()[0]
                print(f'Unused {table} rows: {n:,}')
            # Publish only after a successful full run, never overwrite a file.
            os.link(out,a.output)
        finally: db.close()
    print(f'\nRows: {total:,}')
    for k in ('exact_candidate','near_candidate','runtime_calls_only','no_candidate'):
        n=counts[k]; print(f'{k}: {n:,} ({100*n/total:.2f}%)')
    print(f'Display candidate coverage (exact + near): {counts["exact_candidate"]+counts["near_candidate"]:,}/{total:,} ({100*(counts["exact_candidate"]+counts["near_candidate"])/total:.2f}%)')
    print(f'Preferred display candidate: {sum(prefs.values()):,}/{total:,}')
    print('Among previously unidentified (no V2 or exact bytecode candidate):')
    for k,n in moves.most_common(): print(f'  {k}: {n:,}')
    for label,ctr in [('Evidence tiers',tiers),('Bytecode merge',coverage),('Preferred resolutions (top 20)',prefs),('Flags (can overlap)',flags)]:
        print(label+':')
        for k,n in ctr.most_common(20): print(f'  {k}: {n:,}')
    print(f'CSV: {a.output}\nCandidates are not verified display sizes. Runtime calls do not establish adaptive compatibility.')

if __name__=='__main__': main()
'''
)

# ==========================================================================
# interpret_j2me_resolution_v4
# ==========================================================================
_EMBEDDED['interpret_j2me_resolution_v4'] = (
r'''#!/usr/bin/env python3
"""Merge V3 and lightweight evidence, optionally known mirror filenames.
Standard library only. Preserve V3 unchanged; V4 columns are separate hypotheses.
Mirror CSV must contain sha256 and path (one row per known filename/path).
Only hash-verified lightweight rows are accepted. No Java execution.
"""
import argparse, csv, json, os, re, sqlite3, sys, tempfile
from collections import Counter
from pathlib import Path

KNOWN=set('96x64 96x65 96x96 101x80 104x80 120x160 128x96 128x128 128x160 130x130 132x176 160x128 176x208 176x220 208x208 208x176 220x176 240x320 320x240 240x400 400x240 240x432 432x240 320x480 480x320 352x416 416x352 360x640 640x360 480x800 800x480'.split())
HASH=re.compile(r'[0-9a-f]{64}')
SIZE=re.compile(r'(?<![0-9a-z])([0-9]{2,4})\s*[xX×]\s*([0-9]{2,4})(?![0-9a-z])',re.I)
BASE=set('path sha256 v3_status preferred_display_candidate exact_display_candidates near_display_candidates v3_evidence_tier v3_flags'.split())
LIGHT=set('path sha256 actual_sha256 scan_status baseline_status supported_display_hypotheses tentative_display_hypotheses exact_supported_hypotheses near_supported_hypotheses runtime_references hypothesis_sources flags'.split())
FIELDS='v4_status v4_preferred_display_candidate v4_display_candidates v4_evidence_tier v4_selection_reason light_scan_status light_supported_candidates light_exact_supported_candidates light_near_supported_candidates light_tentative_candidates light_hypothesis_sources light_runtime_references mirror_display_candidates mirror_evidence v4_flags'.split()

def dump(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def load(r,k,default):return json.loads(r[k]) if r and r.get(k) else default
def ranked(s):return sorted(set(s),key=lambda d:(-int(d.split('x')[0])*int(d.split('x')[1]),d))
def check_sizes(s):
    for d in s:
        if not re.fullmatch(r'[1-9]\d*x[1-9]\d*',d):raise ValueError(f'invalid size {d!r}')
    return set(s)
def reader(f,required):
    r=csv.DictReader(f);missing=required-set(r.fieldnames or [])
    if missing:raise ValueError(f'missing columns: {sorted(missing)}')
    return r

def evaluate(b,l,mirrors=()):
    flags=set(load(b,'v3_flags',[])); original=b['v3_status']; pref=b['preferred_display_candidate']; tier=b['v3_evidence_tier']; reason='preserve_v3'; status=original
    exact=check_sizes(load(b,'exact_display_candidates',[])); near=check_sizes(load(b,'near_display_candidates',[])); prior=exact if exact else near
    if pref and pref not in prior:raise ValueError('V3 preferred size absent from candidate pool')
    ok=bool(l and l['actual_sha256']==b['sha256'] and l['scan_status'] in ('ok','partial'))
    ls=l['scan_status'] if ok else 'unverified' if l else 'not_scanned'
    if l and not ok:flags.add('light_unverified')
    if ok and ls=='partial':flags.add('light_partial')
    if ok and l['baseline_status']!=original:flags.add('light_baseline_status_differs')
    supported=check_sizes(load(l,'supported_display_hypotheses',[])) if ok else set()
    tentative=check_sizes(load(l,'tentative_display_hypotheses',[])) if ok else set()
    le=check_sizes(load(l,'exact_supported_hypotheses',[])) if ok else set()
    ln=check_sizes(load(l,'near_supported_hypotheses',[])) if ok else set()
    if le|ln != supported:raise ValueError('light exact/near partition inconsistent')
    runtime=load(l,'runtime_references',[]) if ok else []
    sources=load(l,'hypothesis_sources',{}) if ok else {}
    mirror_sizes={d for d,p in mirrors}; extra=supported|mirror_sizes
    if supported and mirror_sizes and not supported&mirror_sizes:flags.add('light_mirror_disagreement')
    if prior:
        # Preserve all exact V3 candidates and its near evidence separately. A
        # disjoint supported source vetoes a preference, never silently replaces it.
        pool=prior|extra
        if any(s and not s&prior for s in (supported,mirror_sizes)):
            flags.add('v4_disjoint_supported_evidence');pref='';tier='ambiguous';reason='supported_source_disagrees_with_v3'
        elif pref and any(s and pref not in s for s in (supported,mirror_sizes)):
            flags.add('v4_preferred_size_disagreement');pref='';tier='ambiguous';reason='preferred_size_disagreement'
        elif pref and pref in extra:
            flags.add('v4_preferred_size_supported');reason='v3_preference_supported'
        # Do not resolve V3 ambiguity automatically: independent accuracy unknown.
        if extra-prior:flags.add('v4_additional_alternative_candidates')
    elif extra:
        pool=extra;status='additional_candidate'
        if len(pool)==1:
            pref=next(iter(pool));tier='light_supported' if supported else 'mirror_filename_only';reason='unique_additional_candidate'
            if pref in supported and pref in mirror_sizes:tier='light_and_mirror'
        else:pref='';tier='ambiguous';reason='multiple_additional_candidates'
    else:
        pool=set();pref='';tier='none'
        if original=='runtime_calls_only':reason='preserve_v3_runtime_calls'
        elif runtime:status='runtime_references_only';reason='light_references_not_proven_calls'
        else:status='no_candidate';reason='no_supported_candidate'
    if tentative:flags.add('light_tentative_evidence_available')
    if runtime:flags.add('light_runtime_references_available')
    return dict(zip(FIELDS,[status,pref,dump(ranked(pool)),tier,reason,ls,dump(ranked(supported)),dump(ranked(le)),dump(ranked(ln)),dump(ranked(tentative)),dump(sources),dump(runtime),dump(ranked(mirror_sizes)),dump([{'size':d,'path':p} for d,p in mirrors]),dump(sorted(flags))]))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('baseline',type=Path);p.add_argument('--lightweight',type=Path,required=True);p.add_argument('--mirror-paths',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--allow-unused-lightweight',action='store_true');a=p.parse_args()
    csv.field_size_limit(sys.maxsize);a.output.parent.mkdir(parents=True,exist_ok=True)
    if a.output.exists():p.error('output already exists')
    counts=Counter();tiers=Counter();flags=Counter();merge=Counter();pref=Counter();moves=Counter();n=0
    with tempfile.TemporaryDirectory(prefix='.v4-',dir=a.output.parent) as tmp:
        with sqlite3.connect(Path(tmp)/'merge.sqlite') as db:
            db.executescript('CREATE TABLE light(sha TEXT PRIMARY KEY, data TEXT, used INTEGER DEFAULT 0); CREATE TABLE base(sha TEXT PRIMARY KEY); CREATE TABLE mirrors(sha TEXT,size TEXT,path TEXT,PRIMARY KEY(sha,size,path)) WITHOUT ROWID;')
            with a.lightweight.open(encoding='utf-8-sig',newline='') as f:
                for r in reader(f,LIGHT):
                    if not HASH.fullmatch(r['sha256']):raise ValueError('invalid lightweight hash')
                    db.execute('INSERT INTO light(sha,data) VALUES(?,?)',(r['sha256'],dump({k:r[k] for k in LIGHT})))
            if a.mirror_paths:
                with a.mirror_paths.open(encoding='utf-8-sig',newline='') as f:
                    for r in reader(f,{'sha256','path'}):
                        sha=r['sha256'].lower()
                        if not HASH.fullmatch(sha):raise ValueError('invalid mirror hash')
                        for m in SIZE.finditer(r['path']):
                            d=f'{int(m[1])}x{int(m[2])}'
                            if d in KNOWN:db.execute('INSERT OR IGNORE INTO mirrors VALUES(?,?,?)',(sha,d,r['path']))
            db.commit();out=Path(tmp)/'output.csv'
            with a.baseline.open(encoding='utf-8-sig',newline='') as f,out.open('w',encoding='utf-8',newline='') as dst:
                r=reader(f,BASE);cols=r.fieldnames
                if set(cols)&set(FIELDS):raise ValueError('baseline already has V4 columns')
                w=csv.DictWriter(dst,fieldnames=cols+FIELDS);w.writeheader()
                for b in r:
                    sha=b['sha256']
                    if not HASH.fullmatch(sha):raise ValueError('invalid V3 hash')
                    db.execute('INSERT INTO base VALUES(?)',(sha,))
                    match=db.execute('SELECT data FROM light WHERE sha=?',(sha,)).fetchone();l=json.loads(match[0]) if match else None
                    if l:
                        if l['path']!=b['path']:raise ValueError(f'path mismatch for {sha}')
                        db.execute('UPDATE light SET used=1 WHERE sha=?',(sha,))
                    m=list(db.execute('SELECT size,path FROM mirrors WHERE sha=? ORDER BY size,path',(sha,)))
                    v=evaluate(b,l,m);w.writerow({**b,**v});n+=1;counts[v['v4_status']]+=1;tiers[v['v4_evidence_tier']]+=1;merge[v['light_scan_status']]+=1;flags.update(json.loads(v['v4_flags']));moves[(b['v3_status'],v['v4_status'])]+=1
                    if v['v4_preferred_display_candidate']:pref[v['v4_preferred_display_candidate']]+=1
                    if n%10000==0:print(f'Interpreted {n:,}',flush=True);db.commit()
            if not n:raise ValueError('empty baseline')
            unused=db.execute('SELECT count(*) FROM light WHERE used=0').fetchone()[0]
            if unused and not a.allow_unused_lightweight:raise ValueError(f'{unused} unused lightweight rows; check input')
            print(f'Unused lightweight rows: {unused:,}');os.link(out,a.output)
    for k,v in counts.items():print(f'{k}: {v:,} ({100*v/n:.2f}%)')
    cov=sum(counts[k] for k in ('exact_candidate','near_candidate','additional_candidate'));print(f'Numerical candidate coverage: {cov:,}/{n:,} ({100*cov/n:.2f}%)\nPreferred: {sum(pref.values()):,}/{n:,}')
    for label,ctr in [('Evidence tiers',tiers),('Lightweight merge',merge),('Transitions',moves),('Flags',flags),('Preferred resolutions',pref)]:
        print(label+':')
        for k,v in ctr.most_common(20):print(f'  {k}: {v:,}')
    print(f'CSV: {a.output}\nHypotheses only; runtime references are not proof of adaptive compatibility.')
if __name__=='__main__':main()
'''
)

# ==========================================================================
# scan_j2me_advanced
# ==========================================================================
_EMBEDDED['scan_j2me_advanced'] = (
r'''#!/usr/bin/env python3
"""Targeted static J2ME drawing-area scanner. No Java execution.
Uses independent subprocesses with CSV batches, not a multiprocessing pool.
Requires scan_j2me_bytecode.py alongside this file.
"""
import argparse, csv, collections as C, hashlib, io, json, os, re, subprocess, sys, tempfile, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from scan_j2me_bytecode import ClassFile, decode, descriptor, u2, LCD, CANVAS

FIELDS='path sha256 actual_sha256 scan_status drawing_evidence tentative_evidence interface_type ui_evidence errors'.split()
MIB=1024**2

def dump(x): return json.dumps(x,ensure_ascii=True,separators=(',',':'))
def size(w,h): return f'{w}x{h}' if type(w) is int and type(h) is int and 64<=w<=1000 and 64<=h<=1000 else None

def const(c,op,b):
    if 2<=op<=8:return op-3
    if op in (16,17):return int.from_bytes(b,'big',signed=True)
    if op in (18,19):return c.integer(int.from_bytes(b,'big'))
    return None

def method_info(c,m):
    """Block-local symbolic arguments and fields; no assumptions across branches."""
    access,name,desc,code,handlers=m; key=(c.name,name,desc)
    ins,bounds=decode(code,handlers); stack=[]; loc={}; calls=[]; writes=[]; reads=set()
    # Local 0 is stable only when the method never stores into it.
    stable_this=not access&8 and not any(op in (0x3b,0x4b,0x3f,0x43,0x47) or (0x36<=op<=0x3a and b[0]==0) or (op==0x84 and b[0]==0) or op==0xc4 for _,op,b in ins)
    def pop():return stack.pop() if stack else None
    def push(x=None):stack.append(x)
    for p,op,b in ins:
        if p in bounds:
            stack.clear();loc.clear()
            if stable_this:loc[0]=('this',)
            if p==0:
                slot=0 if access&8 else 1
                if slot:loc[0]=('this',)
                for i,t in enumerate(descriptor(desc)[0]):
                    loc[slot]=('arg',i) if t not in ('J','D') else None;slot+=2 if t in ('J','D') else 1
        if 2<=op<=8 or op in (16,17,18,19):push(const(c,op,b))
        elif op==1:push()
        elif op in (0x15,0x19):push(loc.get(b[0]))
        elif 0x1a<=op<=0x1d:push(loc.get(op-0x1a))
        elif 0x2a<=op<=0x2d:push(loc.get(op-0x2a))
        elif op in (0x36,0x3a):loc[b[0]]=pop()
        elif 0x3b<=op<=0x3e:loc[op-0x3b]=pop()
        elif 0x4b<=op<=0x4e:loc[op-0x4b]=pop()
        elif op==0x57:pop()
        elif op==0x59:x=pop();push(x);push(x)
        elif op==0x5f:x=pop();y=pop();push(x);push(y)
        elif op in (0xb2,0xb4):
            f=c.ref(u2(b,0));recv=pop() if op==0xb4 else ('static',)
            if f[2] in ('J','D'):stack.clear();continue
            if f[2]=='I':reads.add(f)
            # Record only this-object or static integer field accesses.
            push(('field',f) if f[2]=='I' and recv in (('this',),('static',)) else None)
        elif op in (0xb3,0xb5):
            f=c.ref(u2(b,0));v=pop();recv=pop() if op==0xb5 else ('static',)
            if f[2] in ('J','D'):stack.clear();continue
            if f[2]=='I':writes.append((f,v if recv in (('this',),('static',)) else None,p))
        elif op in (0xb6,0xb7,0xb8,0xb9):
            ref=c.ref(u2(b,0));args,ret=descriptor(ref[2]); vals=tuple(pop() for _ in args)[::-1];recv=pop() if op!=0xb8 else ('static',)
            if any(t in ('J','D') for t in args) or ret in ('J','D'):stack.clear();continue
            calls.append((ref,vals,recv,p))
            if ret!='V':push()
        elif op==0xbb:push(('new',c.cls(u2(b,0))))
        elif op in (0x60,0x64,0x68,0x6c,0x78,0x7a,0x7c,0x7e,0x80,0x82):
            y=pop();x=pop();v=None
            if type(x) is int and type(y) is int:
                if op==0x60:v=x+y
                elif op==0x64:v=x-y
                elif op==0x68:v=x*y
                elif op==0x6c and y:v=int(x/y)
                elif op==0x78:v=x<<(y&31)
                elif op==0x7a:v=x>>(y&31)
                elif op==0x7c:v=(x&0xffffffff)>>(y&31)
                elif op==0x7e:v=x&y
                elif op==0x80:v=x|y
                elif op==0x82:v=x^y
                if v is not None:v=(v+2**31)%2**32-2**31
            push(v)
        elif op==0xc0:pass
        elif op in (0xbc,0xbd,0xbe):pop();push()
        elif 0x2e<=op<=0x35 and op not in (0x2f,0x31):pop();pop();push()
        elif 0x4f<=op<=0x56 and op not in (0x50,0x52):pop();pop();pop()
        elif op in (0x00,):pass
        else:
            stack.clear();loc.clear()
            if stable_this:loc[0]=('this',)
    return key,calls,writes,reads

def analyze(classes,resources,errors):
    def canvas(n):
        seen=set()
        while n and n not in seen:
            if n in CANVAS- {LCD+'Displayable'}:return True
            seen.add(n);n=classes[n].super if n in classes else ''
        return False
    canv={n for n in classes if canvas(n)}; infos={}
    for c in classes.values():
        for m in c.methods:
            try:
                key,*info=method_info(c,m);infos[key]=info
            except Exception as e:
                errors.append(f'{c.name}.{m[1]}: {e}')
    # Constructor and static initializer reachability via statically bound calls.
    init={k for k in infos if k[1] in ('<init>','<clinit>')}; todo=list(init)
    while todo:
        k=todo.pop()
        for ref,args,recv,p in infos[k][0]:
            if ref in infos and ref not in init and ref[0]==k[0] and recv in (('this',),('static',)):
                init.add(ref);todo.append(ref)
    # Collect possible initialization constants; reject conflicting plausible writes.
    # Dynamic or other writes remain explicitly flagged, not treated as constants.
    initvals=C.defaultdict(set);allwrites=C.defaultdict(set)
    for k,(_,writes,_) in infos.items():
        for f,v,p in writes:
            allwrites[f].add(v)
            if k in init and type(v) is int:initvals[f].add(v)
    values={f:next(iter(v)) for f,v in initvals.items() if len(v)==1 and 64<=next(iter(v))<=1000}
    def resolve(v,args=()):
        if isinstance(v,tuple) and v[:1]==('arg',):return args[v[1]] if v[1]<len(args) else v
        if isinstance(v,tuple) and v[:1]==('field',):return values.get(v[1])
        return v
    def gfx(ref,args):
        o,n,d=ref
        if o==LCD+'Graphics' and n in ('setClip','clipRect','fillRect','drawRect') and d=='(IIII)V' and len(args)==4 and args[:2]==(0,0):return args[2:]
        if o==LCD+'Image' and n=='createImage' and d=='(II)Ljavax/microedition/lcdui/Image;' and len(args)==2:return args
    # Identify simple wrappers from their actual calls, with symbolic argument positions.
    wrappers=C.defaultdict(set)
    for k,(calls,_,_) in infos.items():
        for ref,args,recv,p in calls:
            o,n,d=ref
            if o==LCD+'Graphics' and n in ('setClip','clipRect','fillRect','drawRect') and d=='(IIII)V':wrappers[k].add((args,None))
    # A common wrapper scales coordinates only if a boolean flag is true.
    # Recognize a literal ifeq at entry and the exact four integer loads on
    # its false branch. Only apply this summary to calls passing false.
    for c in classes.values():
        for access,name,desc,code,handlers in c.methods:
            if desc!='(IIIIZ)V' or access&8:continue
            try:
                ins,_=decode(code,handlers)
                if len(ins)<8 or ins[0][1:]!=(0x15,b'\x05') or ins[1][1]!=0x99:continue
                target=ins[1][0]+int.from_bytes(ins[1][2],'big',signed=True)
                for i,(pos,op,b) in enumerate(ins):
                    if pos!=target or i+6>=len(ins):continue
                    tail=ins[i:i+7]
                    if [x[1] for x in tail[:6]]!=[0x2a,0xb4,0x1b,0x1c,0x1d,0x15] or tail[5][2]!=b'\x04':continue
                    if tail[6][1]!=0xb6:continue
                    ref=c.ref(u2(tail[6][2],0))
                    if ref[0]==LCD+'Graphics' and ref[1] in ('setClip','clipRect','fillRect','drawRect') and ref[2]=='(IIII)V':
                        wrappers[(c.name,name,desc)].add((tuple(('arg',j) for j in range(4)),4))
            except Exception:pass
    evidence=[];tentative=[]
    def add(out,kind,w,h,**kw):
        s=size(w,h)
        if s:out.append({'kind':kind,'size':s,**kw})
    for k,(calls,writes,reads) in infos.items():
        for ref,args,recv,p in calls:
            resolved=tuple(resolve(v) for v in args)
            hit=gfx(ref,resolved)
            if hit and any(isinstance(v,tuple) and v[:1]==('field',) for v in args):
                add(evidence,'initialized_field_graphics',*hit,method=list(k),offset=p,api=list(ref),fields=[list(v[1]) for v in args if isinstance(v,tuple) and v[:1]==('field',)],mutable_fields=any(allwrites[v[1]]!={values.get(v[1])} for v in args if isinstance(v,tuple) and v[:1]==('field',)))
            for pattern,condition in sorted(wrappers.get(ref,()),key=repr):
                if condition is not None and (condition>=len(resolved) or resolved[condition]!=0):continue
                r=tuple(resolve(v,resolved) for v in pattern)
                if len(r)==4 and r[:2]==(0,0):add(evidence,'graphics_wrapper',*r[2:],method=list(k),offset=p,api=list(ref),initialization_fields=any(isinstance(v,tuple) and v[:1]==('field',) for v in args))
            # A literal constructor pair is a lead, not a display claim; require
            # the callee to store both arguments in distinct int fields.
            if ref[1]=='<init>' and ref in infos:
                stores={v[1]:f for f,v,_ in infos[ref][1] if isinstance(v,tuple) and v[:1]==('arg',)}
                for i in range(len(resolved)-1):
                    if i in stores and i+1 in stores and stores[i]!=stores[i+1]:
                        add(tentative,'constructor_dimension_pair',*resolved[i:i+2],method=list(k),offset=p,api=list(ref),fields=[list(stores[i]),list(stores[i+1])])
    # Nonstandard initializer sizes: retain only if both values occur together
    # in actual rendering evidence or matching full-screen-like images (handled by V5).
    for k in sorted(init):
        writes=infos[k][1]
        if k[0] not in canv:continue
        for (f,w,p),(g,h,q) in zip(writes,writes[1:]):
            if f!=g and q-p<=12 and values.get(f)==w and values.get(g)==h:
                add(tentative,'canvas_initialization_pair',w,h,method=list(k),offset=p,fields=[list(f),list(g)])
    # Family-specific parser: require the actual loader's reference to /b.vth,
    # resource family, matching sequence of 4 typed tables and a complete tail.
    if 'b.vth' in resources:
        loaders=[]
        for c in classes.values():
            strings={e[1] for e in c.cp if e and e[0]==1}
            if '/b.vth' in strings and 'java/io/InputStream' in strings and canvas(c.name):loaders.append(c.name)
        if loaders and {'a.vth','c.vth','d0.vth'}<=resources.keys():
            try:
                v=parse_vth(resources['b.vth']);add(evidence,'vth_configured_area',v['width'],v['height'],resource='b.vth',loader_classes=loaders,**v)
            except ValueError as e:errors.append(f'b.vth: {e}')
    # Device-managed UI: no custom canvas or Graphics/Canvas references, and
    # actual Display.setCurrent call plus standard high-level widget references.
    refs={e[1] for c in classes.values() for e in c.cp if e and e[0]==1}
    widgets=sorted(x for x in ('Form','List','TextBox','Alert','ChoiceGroup') if LCD+x in refs)
    display_calls=sum(1 for calls,_,_ in infos.values() for r,a,recv,p in calls if r[0]==LCD+'Display' and r[1]=='setCurrent')
    custom=bool(canv or refs & (CANVAS-{LCD+'Displayable'})); custom_item=LCD+'CustomItem' in refs
    graphics=LCD+'Graphics' in refs
    ui='device_managed_likely' if widgets and display_calls and not custom and (not graphics or custom_item) and not errors else 'custom_canvas_present' if custom else 'undetermined'
    evidence.sort(key=dump);tentative.sort(key=dump)
    return evidence,tentative,ui,{'canvas_classes':sorted(canv),'widgets':widgets,'display_set_current_calls':display_calls,'custom_canvas_reference':custom,'graphics_reference':graphics,'custom_item_reference':custom_item}

def parse_vth(data):
    p=0
    def take(n):
        nonlocal p
        if n<0 or p+n>len(data):raise ValueError('truncated configuration')
        b=data[p:p+n];p+=n;return b
    def short():return int.from_bytes(take(2),'little')
    def string():
        nonlocal p
        end=data.find(b'\0',p,min(len(data),p+4096))
        if end<0:raise ValueError('unterminated configuration string')
        p=end+1
    for extra in (2,4,3,4):
        n=short()
        if n>4096:raise ValueError('invalid table length')
        for _ in range(n):string();take(extra)
    selector=take(1)[0]
    if selector>2:raise ValueError('unknown selector')
    take(2);string();take(1);short();offset=p;w=short();h=short();fps=take(1)[0]
    for _ in range(6):string()
    if p!=len(data) or not size(w,h) or fps==0:raise ValueError('configuration tail mismatch')
    return {'width':w,'height':h,'offset':offset,'selector':selector,'selector_dimensions':['96x65','128x128','176x208'][selector],'fps_byte':fps}

def scan(root,row):
    path=row['path'];sha=row['sha256'];actual='';errors=[];e=[];t=[];ui='undetermined';ue={};status='error'
    try:
        p=(root/path).resolve()
        if not p.is_relative_to(root):raise ValueError('path escapes JAR root')
        if p.stat().st_size>64*MIB:raise ValueError('JAR size limit')
        data=p.read_bytes();actual=hashlib.sha256(data).hexdigest()
        if actual!=sha:raise ValueError('SHA-256 mismatch')
        classes={};resources={};budget=0
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                n=info.filename
                if n.endswith('.class'):
                    budget+=info.file_size
                    if info.file_size>2*MIB or budget>64*MIB:errors.append(n+': class size budget');continue
                    try:
                        c=ClassFile(z.read(info));classes[c.name]=c
                    except Exception as ex:errors.append(f'{n}: {ex}')
                elif n in ('a.vth','b.vth','c.vth','d0.vth') and info.file_size<=MIB:resources[n]=z.read(info) if n=='b.vth' else b''
        e,t,ui,ue=analyze(classes,resources,errors);status='partial' if errors else 'ok' if classes else 'no_classes'
    except Exception as ex:errors.append(str(ex))
    return dict(zip(FIELDS,[path,sha,actual,status,dump(e),dump(t),ui,dump(ue),dump(errors)]))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('baseline',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--mode',choices=['unresolved','unknown','all'],default='unresolved');p.add_argument('--workers',type=int,default=1);p.add_argument('--batch-size',type=int,default=250);p.add_argument('--limit',type=int);a=p.parse_args();csv.field_size_limit(sys.maxsize)
    if a.workers<1 or a.batch_size<1:p.error('workers and batch-size must be positive')
    if a.output.exists():p.error('output exists')
    with a.baseline.open(encoding='utf-8-sig',newline='') as f:
        r=csv.DictReader(f);rows=[{k:x[k] for k in ('path','sha256','v4_status')} for x in r if a.mode=='all' or (a.mode=='unknown' and x['v4_status']=='no_candidate') or (a.mode=='unresolved' and x['v4_status'] in ('no_candidate','runtime_calls_only','runtime_references_only'))]
    if a.limit is not None:rows=rows[:a.limit]
    if len({r['sha256'] for r in rows})!=len(rows):p.error('duplicate hashes')
    a.output.parent.mkdir(parents=True,exist_ok=True);start=time.monotonic();root=a.root.resolve();print(f'Selected {len(rows):,} JARs',flush=True)
    with tempfile.TemporaryDirectory(prefix='.advanced-',dir=a.output.parent) as tmp:
        tmp=Path(tmp);out=tmp/'merged.csv'; counts=C.Counter()
        with out.open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader()
            def write(r):
                w.writerow(r);counts[r['scan_status']]+=1;counts['rows']+=1
                if json.loads(r['drawing_evidence']):counts['drawing_evidence']+=1
                if r['interface_type']=='device_managed_likely':counts['device_managed_likely']+=1
            if a.workers==1:
                for i,r in enumerate(rows,1):
                    write(scan(root,r))
                    if i%250==0:print(f'{i:,}/{len(rows):,} | {i/(time.monotonic()-start):.1f} JARs/s',flush=True)
            else:
                jobs=[]
                for i in range(0,len(rows),a.batch_size):
                    b=tmp/f'in-{i}.csv';o=tmp/f'out-{i}.csv';log=tmp/f'log-{i}.txt'
                    with b.open('w',encoding='utf-8',newline='') as g:
                        ww=csv.DictWriter(g,fieldnames=['path','sha256','v4_status']);ww.writeheader();ww.writerows(rows[i:i+a.batch_size])
                    jobs.append((b,o,log,rows[i:i+a.batch_size]))
                def run(job):
                    b,o,log,expected=job
                    with log.open('w') as g:subprocess.run([sys.executable,str(Path(__file__).resolve()),str(root),str(b),'--output',str(o),'--mode','all','--workers','1'],stdout=g,stderr=subprocess.STDOUT,check=True)
                    with o.open(encoding='utf-8',newline='') as g:result=list(csv.DictReader(g))
                    if [(x['sha256'],x['path']) for x in result]!=[(x['sha256'],x['path']) for x in expected]:raise ValueError('batch identity mismatch')
                    return result
                with ThreadPoolExecutor(max_workers=a.workers) as pool:
                    for result in pool.map(run,jobs):
                        for r in result:write(r)
                        print(f"{counts['rows']:,}/{len(rows):,} | {counts['rows']/(time.monotonic()-start):.1f} JARs/s",flush=True)
        os.link(out,a.output)
    print(dict(counts));print(f'Elapsed: {time.monotonic()-start:.2f}s | CSV: {a.output}')
if __name__=='__main__':main()
'''
)

# ==========================================================================
# interpret_j2me_resolution_v5
# ==========================================================================
_EMBEDDED['interpret_j2me_resolution_v5'] = (
r'''#!/usr/bin/env python3
"""Interpret V4 plus verified bytecode and optional targeted advanced evidence.
Preserves original columns. Drawing areas and physical display hypotheses are
separate; runtime references never establish universal compatibility.
Python 3.9+; standard library only. No JAR access or Java execution.
"""
import argparse, collections as C, csv, json, os, re, sqlite3, sys, tempfile
from pathlib import Path
from interpret_j2me_resolution_v3 import KNOWN, near_targets, ranked

FIELDS='v5_status v5_preferred_display_candidate v5_display_candidates v5_evidence_tier v5_selection_reason v5_drawing_candidates v5_preferred_drawing_area v5_drawing_evidence v5_rendering_type v5_runtime_evidence v5_advanced_scan_status v5_advanced_tentative_evidence v5_ui_evidence v5_flags'.split()
HASH=re.compile(r'[0-9a-f]{64}')
BASE=set('path sha256 v4_status v4_preferred_display_candidate v4_display_candidates v4_evidence_tier v4_flags runtime_dimension_calls light_runtime_references'.split())
BC=set('path sha256 actual_sha256 scan_status evidence_hits'.split())
ADV=set('path sha256 actual_sha256 scan_status drawing_evidence tentative_evidence interface_type ui_evidence errors'.split())

def dump(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def load(r,k,default):return json.loads(r[k]) if r and r.get(k) else default

def plausible(s):
    if not isinstance(s,str) or not re.fullmatch(r'[1-9]\d*x[1-9]\d*',s):return False
    return all(64<=int(x)<=1000 for x in s.split('x'))

def verified(r,b):return bool(r and r['actual_sha256']==b['sha256'] and r['scan_status'] in ('ok','partial','no_classes'))

def evaluate(b,bc=None,adv=None):
    flags=set(load(b,'v4_flags',[]));pool=set(load(b,'v4_display_candidates',[]));pref=b['v4_preferred_display_candidate'];tier=b['v4_evidence_tier'];status=b['v4_status'];reason='preserve_v4';groups={}
    if pref and pref not in pool:raise ValueError('V4 preferred display not in candidate pool')
    def group(s):return groups.setdefault(s,{'sites':set(),'methods':set(),'contexts':C.Counter(),'advanced':[],'advanced_sites':set()})
    b_ok=verified(bc,b);a_ok=verified(adv,b)
    if bc and not b_ok:flags.add('v5_bytecode_unverified')
    if adv and not a_ok:flags.add('v5_advanced_unverified')
    if a_ok and adv['scan_status']=='partial':flags.add('v5_advanced_partial')
    if b_ok:
        for hit in load(bc,'evidence_hits',[]):
            s=hit['size'];k=hit['kind']
            if k not in ('origin_set_clip','origin_fill_rect','origin_clip_rect','origin_draw_rect','image_buffer','named_dimension_fields') or not plausible(s):continue
            g=group(s);m=(hit['class'],hit['method'],hit.get('descriptor',''));site=m+(hit['offset'],k)
            if site in g['sites']:continue
            g['sites'].add(site);g['methods'].add(m);g['contexts'][k]+=1
    if a_ok:
        for hit in load(adv,'drawing_evidence',[]):
            s=hit['size'];k=hit['kind']
            if not plausible(s) or k not in ('vth_configured_area','initialized_field_graphics','graphics_wrapper'):continue
            g=group(s);site=(tuple(hit.get('method',[])),hit.get('offset'),k,hit.get('resource'))
            if site in g['advanced_sites']:continue
            g['advanced_sites'].add(site);g['advanced'].append(hit)
    qualified={};new_supported=set();strong_sizes=set()
    for s,g in groups.items():
        c=g['contexts'];direct=sum(c[k] for k in ('origin_set_clip','image_buffer','named_dimension_fields'))
        origin=c['origin_set_clip']+c['origin_fill_rect'];total=sum(c.values())
        a=C.Counter(x['kind'] for x in g['advanced']);nmethods=len(g['methods'])
        # Repeated origin fills alone are useful but not necessarily screen-wide.
        # Keep the previous direct criterion and permit repeated fill/clip evidence.
        old_direct=direct>=2 and (nmethods>=2 or len(c)>=2 or direct>=5) and total>=3
        repeated_fill=c['origin_fill_rect']>=5
        mixed_origin=c['origin_set_clip']>=1 and c['origin_fill_rect']>=2 and origin>=5
        config=bool(a['vth_configured_area'])
        field_graphics=a['initialized_field_graphics']>=2
        wrapper=a['graphics_wrapper']>=3
        qualifies=old_direct or repeated_fill or mixed_origin or config or field_graphics or wrapper
        if not qualifies:continue
        why=[k for k,v in [('direct_graphics',old_direct),('repeated_origin_fill',repeated_fill),('mixed_origin_graphics',mixed_origin),('vth_configuration',config),('initialized_fields',field_graphics),('repeated_graphics_wrapper',wrapper)] if v]
        # Configuration and repeated field/wrapper evidence are drawing-area
        # hypotheses, not proof of a physical display. Preserve nonstandard sizes.
        rank=3 if config or field_graphics else 2 if old_direct or mixed_origin or wrapper else 1
        # Avoid pretending that repeated operations in one routine are independent.
        qualified[s]={'contexts':dict(c),'distinct_bytecode_methods':nmethods,'distinct_bytecode_sites':len(g['sites']),'advanced_contexts':dict(a),'advanced_evidence':g['advanced'],'qualifying_rules':why,'strength_rank':rank,'physical_display_hypotheses':([s] if s in KNOWN else near_targets(s,KNOWN))}
        if config or field_graphics or wrapper or repeated_fill or mixed_origin:strong_sizes.add(s)
    drawing=ranked(qualified)
    # Largest by area *within the strongest tier*; preserve ties, and never
    # imply that smaller qualifying areas are unimportant.
    top=[]
    if drawing:
        rank=max(qualified[s]['strength_rank'] for s in drawing)
        strongest=[s for s in drawing if qualified[s]['strength_rank']==rank]
        area=lambda x: int(x.split('x')[0])*int(x.split('x')[1])
        top=[s for s in strongest if area(s)==max(map(area,strongest))]
    dpref=top[0] if len(top)==1 else ''
    if len(drawing)>1:flags.add('v5_multiple_drawing_areas')
    if len(top)>1:flags.add('v5_drawing_area_tie')
    # Promote only from a strongest qualified area. This is intentionally a
    # hypothesis, not a new whitelist entry. Existing V4 alternatives stay.
    for s in top:
        if s in strong_sizes:new_supported.update(qualified[s]['physical_display_hypotheses'])
    if pool:
        if new_supported and not new_supported&pool:
            pool|=new_supported;pref='';tier='ambiguous';reason='v5_drawing_display_disagreement';flags.add('v5_display_source_disagreement')
        elif pref and new_supported and pref not in new_supported:
            pool|=new_supported;pref='';tier='ambiguous';reason='v5_preference_disagreement';flags.add('v5_display_source_disagreement')
        else:
            if new_supported-pool:flags.add('v5_additional_display_alternatives')
            pool|=new_supported
    elif new_supported:
        pool=new_supported;status='drawing_inferred_candidate';reason='new_drawing_based_display_hypothesis';tier='drawing_inferred' if len(pool)==1 else 'ambiguous';pref=next(iter(pool)) if len(pool)==1 else ''
    runtime=load(b,'runtime_dimension_calls',{});refs=load(b,'light_runtime_references',[])
    ui=load(adv,'ui_evidence',{}) if a_ok else {};device=bool(a_ok and adv['interface_type']=='device_managed_likely' and adv['scan_status']=='ok')
    if device and not drawing and not pool:render='device_managed_likely';status='device_managed_likely';reason='high_level_midp_ui_without_custom_canvas';tier='none'
    elif drawing and (runtime or refs):render='drawing_area_and_runtime_evidence'
    elif drawing:render='fixed_area_evidence'
    elif runtime:render='runtime_calls_detected'
    elif refs:render='runtime_references_detected'
    elif a_ok and adv['interface_type']=='custom_canvas_present':render='custom_canvas_unknown_size'
    else:render='undetermined'
    if not pool and drawing:status='drawing_area_only';reason='drawing_dimensions_not_mapped_to_display';tier='none'
    if device and (drawing or pool):flags.add('v5_device_managed_conflicting_evidence')
    if pool and not pref:flags.add('v5_display_ambiguous')
    return dict(zip(FIELDS,[status,pref,dump(ranked(pool)),tier,reason,dump(drawing),dpref,dump(qualified),render,dump({'calls':runtime,'references':refs}),adv['scan_status'] if a_ok else 'unverified' if adv else 'not_scanned',dump(load(adv,'tentative_evidence',[]) if a_ok else []),dump(ui),dump(sorted(flags))]))

def reader(f,required):
    r=csv.DictReader(f);missing=required-set(r.fieldnames or [])
    if missing:raise ValueError(f'missing columns: {sorted(missing)}')
    return r

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('baseline',type=Path);p.add_argument('--bytecode',type=Path,required=True);p.add_argument('--advanced',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args();csv.field_size_limit(sys.maxsize)
    if a.output.exists():p.error('output already exists')
    a.output.parent.mkdir(parents=True,exist_ok=True);counts=C.Counter();trans=C.Counter();render=C.Counter();flags=C.Counter();pref=C.Counter();drawing=C.Counter();n=cov=drawcov=new=0
    with tempfile.TemporaryDirectory(prefix='.v5-',dir=a.output.parent) as tmp:
        tmp=Path(tmp)
        with sqlite3.connect(tmp/'index.sqlite') as db:
            db.execute('CREATE TABLE sources(source TEXT, sha TEXT, data TEXT, used INTEGER DEFAULT 0, PRIMARY KEY(source,sha)) WITHOUT ROWID');db.execute('CREATE TABLE base(sha TEXT PRIMARY KEY) WITHOUT ROWID')
            for name,path,cols in [('bytecode',a.bytecode,BC),('advanced',a.advanced,ADV)]:
                if not path:continue
                with path.open(encoding='utf-8-sig',newline='') as f:
                    for r in reader(f,cols):
                        if not HASH.fullmatch(r['sha256']):raise ValueError('invalid source SHA-256')
                        db.execute('INSERT INTO sources(source,sha,data) VALUES(?,?,?)',(name,r['sha256'],dump({k:r[k] for k in cols})))
            db.commit();out=tmp/'result.csv'
            with a.baseline.open(encoding='utf-8-sig',newline='') as f,out.open('w',encoding='utf-8',newline='') as g:
                r=reader(f,BASE)
                if set(r.fieldnames)&set(FIELDS):raise ValueError('baseline already has V5 columns')
                w=csv.DictWriter(g,fieldnames=r.fieldnames+FIELDS);w.writeheader()
                for b in r:
                    sha=b['sha256']
                    if not HASH.fullmatch(sha):raise ValueError('invalid baseline SHA-256')
                    db.execute('INSERT INTO base VALUES(?)',(sha,));src={name:json.loads(data) for name,data in db.execute('SELECT source,data FROM sources WHERE sha=?',(sha,))}
                    if any(x['path']!=b['path'] for x in src.values()):raise ValueError(f'path mismatch for {sha}')
                    if src:db.execute('UPDATE sources SET used=1 WHERE sha=?',(sha,))
                    v=evaluate(b,src.get('bytecode'),src.get('advanced'));w.writerow({**b,**v});n+=1
                    counts[v['v5_status']]+=1;render[v['v5_rendering_type']]+=1;flags.update(load(v,'v5_flags',[]));trans[(b['v4_status'],v['v5_status'])]+=1
                    if load(v,'v5_display_candidates',[]):
                        cov+=1
                        if not load(b,'v4_display_candidates',[]):new+=1
                    if load(v,'v5_drawing_candidates',[]):drawcov+=1
                    if v['v5_preferred_display_candidate']:pref[v['v5_preferred_display_candidate']]+=1
                    if v['v5_preferred_drawing_area']:drawing[v['v5_preferred_drawing_area']]+=1
                    if n%10000==0:print(f'Interpreted {n:,}',flush=True);db.commit()
            unused=list(db.execute('SELECT source,count(*) FROM sources WHERE used=0 GROUP BY source'))
            if unused:raise ValueError(f'unused source rows: {unused}')
            if not n:raise ValueError('empty baseline')
            os.link(out,a.output)
    for label,ctr in [('Statuses',counts),('Rendering evidence',render),('Transitions',trans),('Preferred displays',pref),('Preferred drawing areas',drawing),('Flags',flags)]:
        print(label+':')
        for k,v in ctr.most_common(20):print(f'  {k}: {v:,}')
    print(f'Rows: {n:,}\nDisplay candidate coverage: {cov:,}/{n:,} ({cov/n*100:.2f}%)\nNew display candidates: {new:,}\nSingle preferred display: {sum(pref.values()):,}\nDrawing evidence coverage: {drawcov:,}/{n:,} ({drawcov/n*100:.2f}%)\nCSV: {a.output}\nDrawing dimensions and display hypotheses are not verified physical screen sizes.')
if __name__=='__main__':main()
'''
)

# Load dependencies in their original order, preserving their module globals.
# Only the literal source in this file is compiled; JAR data is never executed.
# Optional outer JAR limit (matching the original 64 -> 128 MiB patch).
# These are the only source adaptations: decompression/class budgets unchanged.
_OUTER_LIMIT_RULES = {'scan_j2me_resolution': [('MAX_JAR = 64 * 1024**2', 'MAX_JAR = 64 * 1024**2', 1)], 'scan_j2me_packed_resources': [('path.stat().st_size>64*MIB', 'path.stat().st_size>MAX_JAR', 1), ("'JAR exceeds 64 MiB'", "f'JAR exceeds {MAX_JAR//MIB} MiB'", 1)], 'scan_j2me_bytecode': [('path.stat().st_size>64*MIB', 'path.stat().st_size>MAX_JAR', 1), ('f.read(64*MIB+1)', 'f.read(MAX_JAR+1)', 1), ('len(data)>64*MIB', 'len(data)>MAX_JAR', 1), ("'JAR exceeds 64 MiB'", "f'JAR exceeds {MAX_JAR//MIB} MiB'", 2)], 'scan_j2me_lightweight': [('p.stat().st_size>64*MIB', 'p.stat().st_size>MAX_JAR', 1), ("'JAR exceeds 64 MiB'", "f'JAR exceeds {MAX_JAR//MIB} MiB'", 1)], 'scan_j2me_advanced': [('p.stat().st_size>64*MIB', 'p.stat().st_size>MAX_JAR', 1)]}

def _configure_jar_limit(mib):
    for name in _OUTER_LIMIT_RULES:
        sys.modules[name].MAX_JAR = mib * 1024**2

for _name, _source in _EMBEDDED.items():
    for _before, _after, _count in _OUTER_LIMIT_RULES.get(_name, []):
        if _source.count(_before) != _count:
            raise RuntimeError(f'Unexpected embedded source: {_name}: {_before}')
        _source = _source.replace(_before, _after)
    _module = types.ModuleType(_name)
    _module.__file__ = str(Path(__file__).resolve())
    sys.modules[_name] = _module
    exec(compile(_source, str(Path(__file__).resolve()) + '::' + _name, 'exec'), _module.__dict__)

_configure_jar_limit(64)

# =============================================================================
# Production orchestrator (from run_j2me_resolution_pipeline_v5_1.py)
# =============================================================================
import argparse
import collections
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import time
from contextlib import ExitStack

import scan_j2me_resolution as rawscan
import scan_j2me_packed_resources as packedscan
import scan_j2me_bytecode as bytecode
import scan_j2me_lightweight as lightscan
import interpret_j2me_resolution_v2 as v2
import interpret_j2me_resolution_v3 as v3
import interpret_j2me_resolution_v4 as v4
import scan_j2me_advanced as advscan
import interpret_j2me_resolution_v5 as v5

MIB = 1024 ** 2
HASH = re.compile(r'[0-9a-f]{64}')
MODULES = (rawscan, packedscan, bytecode, lightscan, v2, v3, v4, advscan, v5)
RAW = 'path sha256 size filename_dimensions directory_dimensions manifest_attributes manifest_dimensions image_dimensions image_dimension_counts errors'.split()
PACK = 'path sha256 actual_sha256 baseline_status resources_scanned resource_bytes image_hits candidate_dimensions new_candidate_dimensions errors skipped_resources'.split()
CONFLICTS = set('largest_candidate_area_tie multiple_metadata_sizes manifest_path_disagreement largest_image_metadata_disagreement metadata_image_disagreement additional_image_candidates smaller_strong_image_candidate multiple_strong_image_candidates near_exact_disagreement near_sources_disagree v3_preference_ambiguous v4_disjoint_supported_evidence v4_preferred_size_disagreement v4_additional_alternative_candidates scan_errors packed_scan_errors packed_resources_skipped light_partial'.split())
EXTRA = ['pipeline_deep_decision']
csv.field_size_limit(sys.maxsize)

def sha_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(MIB), b''):
            h.update(chunk)
    return h.hexdigest()

def atom_json(path, value):
    tmp = path.with_suffix(path.suffix + '.part')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=True, indent=2, sort_keys=True)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

def reader(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)

def writer(stack, path, fields):
    f = stack.enter_context(path.open('w', encoding='utf-8', newline=''))
    w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
    return w

def encode(row, dump=json.dumps):
    return {k: dump(v) if isinstance(v, (list, dict, bool)) else v for k,v in row.items()}

def safe_path(root, name):
    p = (root / name).resolve()
    if not p.is_relative_to(root) or Path(name).is_absolute():
        raise ValueError(f'path outside root: {name!r}')
    return p

def load_models(path):
    models = dict(lightscan.MODELS)
    if path:
        extra = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(extra, dict) or any(not isinstance(k,str) or not k.strip() or v not in lightscan.KNOWN for k,v in extra.items()):
            raise ValueError('invalid model map')
        models.update(extra)
    return models

def packed_row(root, base):
    hits, errors, skipped, nbytes, nres, actual = packedscan.scan_jar(root, base, 16*MIB, 64*MIB)
    dims = {f"{h['width']}x{h['height']}" for h in hits} & packedscan.CANDIDATES
    new = dims - set(json.loads(base['image_evidence']))
    return encode(dict(path=base['path'],sha256=base['sha256'],actual_sha256=actual,baseline_status=base['status'],resources_scanned=nres,resource_bytes=nbytes,image_hits=hits,candidate_dimensions=sorted(dims),new_candidate_dimensions=sorted(new),errors=errors,skipped_resources=skipped), packedscan.dump)

def byte_row(root, base):
    actual,hits,runtime,classes,methods,budget,errors,skips = bytecode.scan_jar(root,base,4*MIB,32*MIB)
    status = 'unverified' if actual != base['sha256'] else 'partial' if errors or skips else 'ok' if classes else 'no_classes'
    info = bytecode.interpret(base,hits,runtime)
    return encode(dict(path=base['path'],sha256=base['sha256'],actual_sha256=actual,baseline_status=base['status'],baseline_preferred_image_resolution=base['preferred_image_resolution'],scan_status=status,classes_scanned=classes,methods_scanned=methods,class_bytes_budgeted=budget,**info,evidence_hits=hits,errors=errors,skipped_resources=skips),bytecode.dump)

def rebase_light(light, b):
    """Only the baseline-dependent fields change when deep evidence is added."""
    r = dict(light)
    prior = set(json.loads(b['exact_display_candidates'])) | set(json.loads(b['near_display_candidates']))
    supported = set(json.loads(r['supported_display_hypotheses']))
    flags = json.loads(r['flags'])
    # Match the original flag ordering exactly.
    flags = [x for x in flags if x != 'disjoint_baseline_supported']
    if prior and supported and not prior & supported:
        flags.insert(int('multiple_supported_hypotheses' in flags), 'disjoint_baseline_supported')
    r.update(baseline_status=b['v3_status'],new_supported_hypotheses=lightscan.dump(sorted(supported-prior)),previous_candidate_agreement=lightscan.dump(sorted(supported&prior)),flags=lightscan.dump(flags))
    return r

def deep_decision(mode, base, provisional, light):
    if mode == 'all': return 'scan_all'
    if mode == 'none': return 'skip_disabled'
    if not provisional['v4_preferred_display_candidate']: return 'scan_no_preference'
    if mode == 'unknown': return 'skip_existing_preference'
    flags = set(json.loads(provisional['v4_flags']))
    if flags & CONFLICTS or light['scan_status'] != 'ok': return 'scan_conflict_or_partial'
    # Only skip clear strong graphics or a single explicit metadata size.
    # Light-only and near-only hypotheses are not sufficient to skip deep analysis.
    if base['status'] in {'strong_image_evidence_only','metadata_present'}:
        return 'skip_strong_or_metadata'
    return 'scan_insufficient_evidence'

def verify_hash(row, expected, stage):
    if row.get('actual_sha256') != expected:
        raise ValueError(f"{stage}: unreadable/changed JAR: {row['path']!r}; expected {expected}, got {row.get('actual_sha256')!r}")

def scan_one(root, row, mode, models, advanced_mode):
    path, expected = row['path'], row['sha256']
    p = safe_path(root,path)
    if p.stat().st_size > rawscan.MAX_JAR: raise ValueError(f'JAR exceeds {rawscan.MAX_JAR//MIB} MiB: {path}')
    with p.open('rb') as f: data = f.read(rawscan.MAX_JAR+1)
    if len(data) > rawscan.MAX_JAR: raise ValueError(f'JAR exceeds {rawscan.MAX_JAR//MIB} MiB: {path}')
    raw = encode(rawscan.inspect(path,data)); del data
    if raw['sha256'] != expected: raise ValueError(f'changed JAR: {path!r}')
    initial = v2.interpret(raw)
    packed = packed_row(root,initial); verify_hash(packed,expected,'packed')
    base = v2.interpret(raw,packed,True)
    pre = {**base, **v3.evaluate(base,raw,None,packed,packed_requested=True)}
    light = lightscan.scan((root,pre,models,True)); verify_hash(light,expected,'lightweight')
    provisional = {**pre, **v4.evaluate(pre,light)}
    decision = deep_decision(mode,base,provisional,light)
    bc = None
    if decision.startswith('scan_'):
        bc = byte_row(root,base); verify_hash(bc,expected,'bytecode')
        final3 = {**base, **v3.evaluate(base,raw,bc,packed,packed_requested=True)}
        light = rebase_light(light, final3)
    else: final3 = pre
    final = {**final3, **v4.evaluate(final3,light), 'pipeline_deep_decision':decision}
    adv = None
    selected = (advanced_mode == 'all' or
                (advanced_mode == 'unresolved' and final['v4_status'] in {'no_candidate','runtime_calls_only','runtime_references_only'}) or
                (advanced_mode == 'unknown' and final['v4_status'] == 'no_candidate'))
    if selected:
        adv = advscan.scan(root, final); verify_hash(adv,expected,'advanced')
    final5 = {**final, **v5.evaluate(final,bc,adv), 'pipeline_advanced_decision':'scan_advanced' if selected else 'skip_advanced'}
    return raw,packed,bc,light,final,adv,final5

# Each subprocess writes an entire small batch to a private temporary directory.
# A completion marker is published only after every CSV is flushed and hashed.
FILES = ('raw.csv','packed.csv','bytecode.csv','lightweight.csv','combined_v4.csv','advanced.csv','combined_v5.csv')

def run_batch(work, batch, cfg):
    # Also lock each batch: if a launcher is killed abruptly, a surviving
    # subprocess cannot race a replacement launcher on the same batch.
    import fcntl
    with (work/'logs'/f'{batch:06d}.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if check_batch(work,cfg['inventory']['batches'][batch]):
            print(f'Batch {batch} already committed',flush=True);return
        _run_batch(work,batch,cfg)

def _run_batch(work, batch, cfg):
    root = Path(cfg['root']); mode = cfg['deep']; models = cfg['models']
    inp = work/'batches'/f'{batch:06d}.csv'
    done = work/'completed'/f'{batch:06d}'
    tmp = work/'completed'/f'{batch:06d}.part'
    if done.exists(): raise ValueError('batch already committed')
    if tmp.exists(): shutil.rmtree(tmp)
    tmp.mkdir()
    rows = list(reader(inp)); counts = collections.Counter(); start=time.monotonic()
    if not rows: raise ValueError('empty batch')
    with ExitStack() as stack:
        wr = [writer(stack,tmp/name,fields) for name,fields in zip(FILES[:4],(RAW,PACK,bytecode.FIELDS,lightscan.FIELDS))]
        final_writer = None
        advanced_writer = writer(stack,tmp/'advanced.csv',advscan.FIELDS)
        v5_writer = None
        for i,row in enumerate(rows,1):
            raw,pack,bc,light,final,adv,final5 = scan_one(root,row,mode,models,cfg['advanced'])
            for w,r in zip(wr,(raw,pack,bc,light)):
                if r is not None: w.writerow(r)
            if final_writer is None: final_writer = writer(stack,tmp/FILES[4],list(final))
            final_writer.writerow(final)
            if adv is not None: advanced_writer.writerow(adv)
            if v5_writer is None: v5_writer = writer(stack,tmp/'combined_v5.csv',list(final5))
            v5_writer.writerow(final5)
            counts[final['pipeline_deep_decision']]+=1
            if i%50==0 or i==len(rows): print(f'{i}/{len(rows)} ({i/max(.001,time.monotonic()-start):.1f} JARs/s)',flush=True)
    # Verify content digests on every resume; output rows checked at final merge.
    hashes={name:sha_file(tmp/name) for name in FILES}
    for name in FILES:
        with (tmp/name).open('rb') as f: os.fsync(f.fileno())
    atom_json(tmp/'done.json',dict(rows=len(rows),decisions=dict(counts),input_sha256=sha_file(inp),files=hashes))
    os.replace(tmp,done)
    print(f'Batch {batch} complete: {len(rows)} JARs',flush=True)

def code_fingerprint():
    return {'standalone_version': VERSION, 'scan_resolutions.py': sha_file(Path(__file__)), **{name + '.py': hashlib.sha256(source.encode('utf-8')).hexdigest() for name, source in _EMBEDDED.items()}}

def create_inventory(args, work, root):
    # Hash-based deduplication. Preserve every encountered path in a separate CSV.
    # On full discovery, this is a separate disk-read pass by design.
    if args.baseline:
        source = reader(args.baseline)
        if args.limit: source=itertools.islice(source,args.limit)
        iterable=((r['path'],r['sha256']) for r in source)
    else:
        paths=sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p.suffix.lower()=='.jar')
        if args.limit: paths=random.Random(args.seed).sample(paths,min(args.limit,len(paths)))
        iterable=((p,None) for p in paths)
    seen={}; paths_seen=set(); batch=[]; batches=[]; n=0; excluded=0; exclusion_counts=collections.Counter()
    def flush():
        bid=len(batches); p=work/'batches'/f'{bid:06d}.csv'
        with ExitStack() as stack:
            w=writer(stack,p,['path','sha256']);w.writerows(batch)
        batches.append(dict(id=bid,rows=len(batch),sha256=sha_file(p)));batch.clear()
    with ExitStack() as stack:
        aliases=writer(stack,work/'inventory_paths.csv',['path','sha256','canonical_path'])
        exclusions=writer(stack,work/'inventory_exclusions.csv',['path','size_bytes','expected_sha256','reason','detail'])
        for name,h in iterable:
            if name in paths_seen: raise ValueError(f'duplicate inventory path: {name!r}')
            paths_seen.add(name);p=safe_path(root,name)
            size=None; reason=None; detail=''
            if h is not None and not HASH.fullmatch(h): raise ValueError(f'invalid SHA-256: {name!r}')
            try:
                import stat
                st=p.stat();size=st.st_size
                if not stat.S_ISREG(st.st_mode):
                    reason='not_regular_file'
                elif size>rawscan.MAX_JAR:
                    reason='oversized';detail=f'{size} bytes exceeds {rawscan.MAX_JAR} byte limit'
                elif h is None:
                    h=sha_file(p)
                elif h in seen and sha_file(p)!=h:
                    # Hash integrity failures are never silently excluded.
                    raise ValueError(f'changed duplicate JAR: {name!r}')
            except FileNotFoundError as exc:
                reason='missing';detail=str(exc)
            except OSError as exc:
                reason='unreadable';detail=str(exc)
            if reason:
                exclusions.writerow(dict(path=name,size_bytes=size,expected_sha256=h or '',reason=reason,detail=detail))
                excluded+=1;exclusion_counts[reason]+=1
                print(f'Inventory exclusion ({reason}): {name!r} {detail}',flush=True)
                if not args.skip_inventory_errors:
                    raise ValueError('inventory exclusion; inspect inventory_exclusions.csv or explicitly use --skip-inventory-errors in a fresh work directory')
                continue
            if h not in seen:
                seen[h]=name;batch.append(dict(path=name,sha256=h))
                if len(batch)>=args.batch_size:flush()
            aliases.writerow(dict(path=name,sha256=h,canonical_path=seen[h]));n+=1
            if n%10000==0:print(f'Inventory: {n:,} paths, {len(seen):,} unique hashes',flush=True)
        if batch:flush()
    if not n: raise ValueError('no JARs selected')
    print(f'Inventory: {n:,} paths, {len(seen):,} unique hashes, {len(batches):,} batches',flush=True)
    print(f'Inventory exclusions: {excluded:,} paths ({dict(exclusion_counts)})',flush=True)
    return dict(batches=batches,paths=n,unique=len(seen),aliases_sha256=sha_file(work/'inventory_paths.csv'),excluded_paths=excluded,exclusion_counts=dict(exclusion_counts),exclusions_sha256=sha_file(work/'inventory_exclusions.csv'))

def check_batch(work, b):
    bid=b['id'];inp=work/'batches'/f'{bid:06d}.csv';done=work/'completed'/f'{bid:06d}'
    if sha_file(inp)!=b['sha256']:raise ValueError(f'input batch {bid} changed')
    if not done.exists():return False
    m=json.loads((done/'done.json').read_text())
    if m['input_sha256']!=b['sha256'] or m['rows']!=b['rows'] or set(m['files'])!=set(FILES):raise ValueError(f'invalid completion marker for batch {bid}')
    for name,digest in m['files'].items():
        if sha_file(done/name)!=digest:raise ValueError(f'corrupted completed batch {bid}: {name}; inspect before deleting that batch to rerun')
    return True

def execute(work,cfg,workers):
    todo=collections.deque(b['id'] for b in cfg['inventory']['batches'] if not check_batch(work,b))
    total=len(cfg['inventory']['batches']); done=total-len(todo); active={};start=time.monotonic(); newrows=0
    print(f'Completed batches: {done}/{total}; starting {workers} independent processes',flush=True)
    try:
        while todo or active:
            while todo and len(active)<workers:
                bid=todo.popleft();log=(work/'logs'/f'{bid:06d}.log').open('a')
                try:proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'_batch',str(work),str(bid)],stdout=log,stderr=subprocess.STDOUT)
                finally:log.close()
                active[bid]=proc
            time.sleep(.1)
            for bid,p in list(active.items()):
                rc=p.poll()
                if rc is None:continue
                del active[bid]
                if rc:raise RuntimeError(f'Batch {bid} failed (exit {rc}); see {work}/logs/{bid:06d}.log. Completed batches retained.')
                b=cfg['inventory']['batches'][bid]
                if not check_batch(work,b):raise RuntimeError(f'batch {bid} missing commit')
                done+=1;newrows+=b['rows']
                print(f'Batches {done}/{total} | {newrows:,} newly committed JARs | {newrows/max(.001,time.monotonic()-start):.1f} JARs/s',flush=True)
    finally:
        for p in active.values():
            if p.poll() is None:p.terminate()
        for p in active.values():
            try:p.wait(timeout=5)
            except subprocess.TimeoutExpired:p.kill();p.wait()

def merge(work,cfg):
    # Validate exact per-batch row identity and all stage hashes. No large in-RAM evidence tables.
    finaldir=work/'results';tmp=work/'results.part'
    if finaldir.exists():
        m=json.loads((finaldir/'summary.json').read_text());
        if m['unique_jars']!=cfg['inventory']['unique'] or set(m['files'])!=set(FILES) or any(sha_file(finaldir/name)!=h for name,h in m['files'].items()):raise ValueError('final merged files changed; inspect before deleting results directory')
        print('Merged outputs already verified:',finaldir);return
    if tmp.exists():shutil.rmtree(tmp)
    tmp.mkdir();counts=collections.Counter();tiers=collections.Counter();decisions=collections.Counter();advanced_decisions=collections.Counter();render=collections.Counter();preferred=0;total=0;display_coverage=0;drawing_coverage=0
    with ExitStack() as stack:
        writers={};headers={}
        for b in cfg['inventory']['batches']:
            bid=b['id'];done=work/'completed'/f'{bid:06d}'; expected={r['sha256']:r['path'] for r in reader(work/'batches'/f'{bid:06d}.csv')}; deep_expected=set(); advanced_expected=set()
            # Read V5 first to establish expected bytecode and advanced rows.
            for name in ('combined_v5.csv',*FILES[:-1]):
                with (done/name).open(encoding='utf-8',newline='') as f:
                    rd=csv.DictReader(f);seen=set()
                    if name not in writers:headers[name]=rd.fieldnames;writers[name]=writer(stack,tmp/name,rd.fieldnames)
                    elif rd.fieldnames!=headers[name]:raise ValueError(f'header mismatch {bid} {name}')
                    for row in rd:
                        h=row['sha256']
                        if h in seen or expected.get(h)!=row['path']:raise ValueError(f'row mismatch {bid} {name}')
                        if 'actual_sha256' in row:verify_hash(row,h,name)
                        seen.add(h);writers[name].writerow(row)
                        if name=='combined_v5.csv':
                            decision=row['pipeline_deep_decision'];decisions[decision]+=1
                            if decision.startswith('scan_'):deep_expected.add(h)
                            ad=row['pipeline_advanced_decision'];advanced_decisions[ad]+=1
                            if ad=='scan_advanced':advanced_expected.add(h)
                            counts[row['v5_status']]+=1;tiers[row['v5_evidence_tier']]+=1;render[row['v5_rendering_type']]+=1
                            preferred+=bool(row['v5_preferred_display_candidate']);total+=1
                            display_coverage+=bool(json.loads(row['v5_display_candidates']))
                            drawing_coverage+=bool(json.loads(row['v5_drawing_candidates']))
                    wanted=deep_expected if name=='bytecode.csv' else advanced_expected if name=='advanced.csv' else set(expected)
                    if seen!=wanted:raise ValueError(f'missing rows {bid} {name}')
    if total!=cfg['inventory']['unique']:raise ValueError('final count mismatch')
    summary=dict(unique_jars=total,inventory_paths=cfg['inventory']['paths'],inventory_excluded_paths=cfg['inventory']['excluded_paths'],inventory_exclusion_counts=cfg['inventory']['exclusion_counts'],status=dict(counts),evidence_tiers=dict(tiers),deep_decisions=dict(decisions),advanced_decisions=dict(advanced_decisions),rendering_types=dict(render),preferred=preferred,display_coverage=display_coverage,drawing_coverage=drawing_coverage,files={name:sha_file(tmp/name) for name in FILES})
    atom_json(tmp/'summary.json',summary);os.replace(tmp,finaldir)
    print(json.dumps({k:v for k,v in summary.items() if k!='files'},indent=2));print('Merged outputs:',finaldir,flush=True)

# =============================================================================
# V5.2 path-evidence correction and catalogue reconciliation
# =============================================================================
import gzip
import io
import tempfile
from pathlib import PurePosixPath

# The archive uses xHH byte escapes for some non-ASCII filenames. Mask runs
# rather than guessing an encoding (UTF-8, Shift-JIS, etc.). Do not apply this
# rule to manifest attributes or in-JAR strings.
ESCAPED_BYTES = re.compile(r'(?:x[0-9a-f]{2}){2,}', re.I)
PATH_DIM = re.compile(r'(?<!\d)(\d{2,4})\s*[xX×хХ*]\s*(\d{2,4})(?!\d)')
PUBLIC_FIELDS = ('sha256','v5_preferred_display_candidate','v5_display_candidates',
                 'v5_preferred_drawing_area','v5_drawing_candidates','v5_status',
                 'v5_evidence_tier','v5_rendering_type','v5_flags')
LEGACY_INSPECT = rawscan.inspect
LEGACY_PATH_PARSER = False


def mask_encoded_bytes(text):
    return ESCAPED_BYTES.sub(lambda m: ' ' * len(m.group()), text)


def corrected_path_dims(path):
    p = PurePosixPath(path)
    return (rawscan.dims(mask_encoded_bytes(p.name)),
            rawscan.dims(mask_encoded_bytes(str(p.parent))))


def inspect_corrected(name, data):
    row = LEGACY_INSPECT(name, data)
    if not LEGACY_PATH_PARSER:
        row['filename_dimensions'], row['directory_dimensions'] = corrected_path_dims(name)
    return row


rawscan.inspect = inspect_corrected


def catalogue_path_sizes(path):
    """Known sizes in leaf filenames or exact dimension-labelled parent dirs.

    No general collection-name inference, comma syntax, device-model guesses,
    or promotion of arbitrary nonstandard sizes from new paths.
    """
    p = PurePosixPath(path.replace('\\','/'))
    def matches(text):
        return {f'{int(w)}x{int(h)}' for w,h in PATH_DIM.findall(mask_encoded_bytes(text))} & v3.KNOWN
    result = matches(p.name)
    parent = mask_encoded_bytes(p.parent.name).strip()
    if PATH_DIM.fullmatch(parent):
        result.update(matches(parent))
    return result


def read_json_gz(path):
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        return json.load(f)


def catalogue_paths(repo, extra_csv=None):
    data = repo/'data'; manifest = json.loads((data/'manifest.json').read_text(encoding='utf-8'))
    expected_schema = ['sha256','sha1','size','sources','primary_midlet_metadata']
    if manifest.get('schema_version') != 4 or manifest.get('schema') != expected_schema:
        raise ValueError('Expected schema-4 catalogue')
    count, chunk = manifest['unique_files'], manifest['record_chunk']
    hints = {}; hashes = set(); stats = collections.Counter(); previous = ''
    def add(sha, path, source):
        if not isinstance(path,str): raise ValueError('Expected string path')
        sizes = catalogue_path_sizes(path)
        if sizes:
            e = hints.setdefault(sha,{})
            for d in sizes:
                e.setdefault(d,set()).add((source,path))
            stats[source+'_labelled_paths'] += 1
    for i in range((count+chunk-1)//chunk):
        name=f'{i:04d}.json.gz'
        records=read_json_gz(data/'records'/name)
        details=read_json_gz(data/'details'/name)
        if len(records)!=len(details) or len(records)!=min(chunk,count-i*chunk):
            raise ValueError(f'Catalogue shard length mismatch: {name}')
        for record, detail in zip(records,details):
            sha=record[0]
            if not HASH.fullmatch(sha) or sha<=previous: raise ValueError('Catalogue SHA ordering mismatch')
            previous=sha; hashes.add(sha)
            sources=record[3]
            for coll,filename,path,crc in sources:
                add(sha,path,'archive_member')
                if filename != PurePosixPath(path).name: add(sha,filename,'archive_filename')
            if {d[0] for d in detail}!={s[0] for s in sources}: raise ValueError(f'Detail collections disagree: {sha}')
            for coll,attrs,paths,npaths in detail:
                if npaths<len(paths): raise ValueError(f'Invalid path count: {sha}')
                stats['historical_paths_available']+=len(paths)
                stats['historical_paths_omitted']+=npaths-len(paths)
                for path in paths: add(sha,path,'historical_path')
        if (i+1)%25==0: print(f'Catalogue shards: {i+1}',flush=True)
    if len(hashes)!=count: raise ValueError('Catalogue count mismatch')
    if extra_csv:
        opener=gzip.open if extra_csv.suffix=='.gz' else open
        with opener(extra_csv,'rt',encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                sha=r['sha256'].lower()
                if sha not in hashes: raise ValueError(f'Extra path hash not in catalogue: {sha}')
                add(sha,r['path'],'extra_verified_path')
    return hashes,hints,dict(stats)


def apply_path_evidence(row, paths):
    """Supplement the content-based V5 result; never select among alternatives."""
    out=dict(row); flags=set(json.loads(out['v5_flags'])); pool=set(json.loads(out['v5_display_candidates']))
    pref=out['v5_preferred_display_candidate']; sizes=set(paths)
    if not sizes: return out
    if len(sizes)>1: flags.add('v52_multiple_path_sizes')
    if pref and pref in sizes: flags.add('v52_path_supports_preference')
    if out['v5_status']=='device_managed_likely':
        flags.add('v52_path_device_managed_conflict')
    elif not pool:
        pool=sizes; out['v5_status']='additional_candidate'
        out['v5_preferred_display_candidate']=next(iter(sizes)) if len(sizes)==1 else ''
        out['v5_evidence_tier']='path_only' if len(sizes)==1 else 'ambiguous'
        flags.add('v52_path_only_candidate')
    else:
        if sizes-pool: flags.add('v52_path_additional_alternatives')
        if not sizes&pool or (pref and pref not in sizes):
            flags.add('v52_path_display_disagreement')
            out['v5_preferred_display_candidate']='';out['v5_evidence_tier']='ambiguous'
        pool |= sizes
    if pool and not out['v5_preferred_display_candidate']: flags.add('v5_display_ambiguous')
    out['v5_display_candidates']=v5.dump(v3.ranked(pool));out['v5_flags']=v5.dump(sorted(flags))
    return out


def conflict_strength(row, paths):
    """Explain a prospective path veto using saved content evidence.

    A manifest is a declaration, not proof of physical compatibility. Graphics
    plus direct bytecode are corroborating observations, not independent tests.
    Do not count duplicate path strings as independent votes.
    """
    pref=row['v5_preferred_display_candidate']
    if not pref or pref in paths or not paths:
        return ''
    manifests={m['size'] for m in json.loads(row['manifest_evidence'])}
    direct=set(json.loads(row['bytecode_direct_candidates']))
    images=set(json.loads(row['ranked_image_candidates']))
    flags=set(json.loads(row['v5_flags']))
    # An internal contradiction should not be hidden by the weighting policy.
    if flags & {'exact_sources_disagree','near_exact_disagreement',
                'manifest_path_disagreement','largest_image_metadata_disagreement',
                'metadata_image_disagreement','v5_display_source_disagreement',
                'v4_disjoint_supported_evidence','v4_preferred_size_disagreement'}:
        return 'internal_disagreement'
    if manifests and manifests != {pref}:
        return 'competing_manifest'
    if direct and pref not in direct:
        return 'competing_direct_bytecode'
    # Even a unique manifest declaration should not automatically defeat a
    # competing size supported by both images and direct bytecode.
    if (set(paths)-{pref}) & direct & images:
        return 'competing_corroboration'
    if manifests == {pref}:
        return 'unique_manifest'
    if (row['v5_evidence_tier']=='corroborated_exact' and direct=={pref}
            and pref in images and row['bytecode_scan_status']=='ok'):
        return 'image_and_unique_direct_bytecode'
    return 'insufficient_content_corroboration'


def apply_weighted_path_evidence(row, paths):
    out=apply_path_evidence(row,paths)
    reason=conflict_strength(row,paths)
    flags=set(json.loads(out['v5_flags']))
    if reason and 'v52_path_display_disagreement' in flags:
        pref=row['v5_preferred_display_candidate']
        if 'x'.join(reversed(pref.split('x'))) in paths:
            flags.add('v53_path_orientation_reversal')
        if reason in {'unique_manifest','image_and_unique_direct_bytecode'}:
            out['v5_preferred_display_candidate']=pref
            out['v5_evidence_tier']=row['v5_evidence_tier']
            flags.discard('v5_display_ambiguous')
            flags.add('v53_preference_retained_'+reason)
        else:
            flags.add('v53_preference_withheld_'+reason)
        out['v5_flags']=v5.dump(sorted(flags))
    return out,reason


class EvidenceStreams:
    """Merged stage CSVs are in pipeline order; read monotonically on demand."""
    def __init__(self,stack,root):
        self.streams={}; self.root=root; self.stack=stack
    def get(self, name, row):
        if name not in self.streams:
            self.streams[name]=csv.DictReader(self.stack.enter_context((self.root/name).open(encoding='utf-8-sig',newline='')))
        for r in self.streams[name]:
            if r['sha256']==row['sha256']:
                if r['path']!=row['path'] or r.get('actual_sha256',r['sha256'])!=row['sha256']:
                    raise ValueError(f'Evidence identity mismatch {name}: {row["sha256"]}')
                return r
        raise ValueError(f'Missing/out-of-order evidence {name}: {row["sha256"]}')


def rerank_from_evidence(old, raw, packed, bc, light, advanced):
    base=v2.interpret(raw,packed,True)
    final3={**base,**v3.evaluate(base,raw,bc,packed,packed_requested=True)}
    final4={**final3,**v4.evaluate(final3,rebase_light(light,final3))}
    return {**final4,**v5.evaluate(final4,bc,advanced)}


def correct_old_path(row, streams, followup=None):
    filename,directory=corrected_path_dims(row['path'])
    oldfile=json.loads(row['filename_dimensions']);olddir=json.loads(row['directory_dimensions'])
    if set(filename)==set(oldfile) and set(directory)==set(olddir):
        if followup is not None: raise ValueError(f'Unexpected follow-up for unchanged path: {row["sha256"]}')
        return row,False,row
    # Re-evaluate the actual evidence, not a guessed replacement. Confirm the
    # original interpretation is reproducible before changing anything.
    raw=streams.get('raw.csv',row); packed=streams.get('packed.csv',row)
    bc=streams.get('bytecode.csv',row) if row['pipeline_deep_decision'].startswith('scan_') else None
    light=streams.get('lightweight.csv',row)
    advanced=streams.get('advanced.csv',row) if row['pipeline_advanced_decision']=='scan_advanced' else None
    prior=rerank_from_evidence(row,raw,packed,bc,light,advanced)
    for field in PUBLIC_FIELDS:
        if field in ('v5_display_candidates','v5_drawing_candidates','v5_flags'):
            equal=json.loads(prior[field])==json.loads(row[field])
        else: equal=prior[field]==row[field]
        if not equal: raise ValueError(f'V5 baseline cannot be reproduced for {row["sha256"]}: {field}')
    raw=dict(raw,filename_dimensions=v5.dump(filename),directory_dimensions=v5.dump(directory))
    corrected=rerank_from_evidence(row,raw,packed,bc,light,advanced)
    flags=set(json.loads(corrected['v5_flags']));flags.add('v52_encoded_path_corrected')
    if advanced is None and corrected['v4_status'] in ('no_candidate','runtime_calls_only','runtime_references_only'):
        flags.add('v52_advanced_not_available_after_path_correction')
    corrected['v5_flags']=v5.dump(sorted(flags))
    before={**row,**corrected}
    if followup is None: return before,True,before
    if 'v52_advanced_not_available_after_path_correction' not in flags:
        raise ValueError(f'Unexpected advanced follow-up: {row["sha256"]}')
    # The follow-up may have used an alias or hash-based filename. Only reuse
    # its verified, content-derived advanced evidence; keep the original path,
    # raw graphics, manifest, bytecode and lightweight evidence.
    corrected=rerank_from_evidence(row,raw,packed,bc,light,followup)
    flags=set(json.loads(corrected['v5_flags']))
    flags.update({'v52_encoded_path_corrected','v53_advanced_followup_merged'})
    corrected['v5_flags']=v5.dump(sorted(flags))
    return {**row,**corrected},True,before


def read_advanced_followup(root):
    if root is None: return {}
    path=root/'advanced.csv'
    summary=json.loads((root/'summary.json').read_text(encoding='utf-8'))
    if summary.get('files',{}).get('advanced.csv')!=sha_file(path):
        raise ValueError('Follow-up advanced.csv checksum differs from run summary')
    rows={}
    with path.open(encoding='utf-8-sig',newline='') as f:
        rd=csv.DictReader(f)
        if not v5.ADV.issubset(rd.fieldnames or []): raise ValueError('Missing advanced evidence columns')
        for r in rd:
            h=r['sha256']
            if not HASH.fullmatch(h) or h in rows or not v5.verified(r,r):
                raise ValueError(f'Duplicate or unverified advanced follow-up: {h}')
            rows[h]=r
    if not rows or len(rows)!=summary['unique_jars'] or summary.get('advanced_decisions')!={'scan_advanced':len(rows)}:
        raise ValueError('Follow-up must contain one advanced scan for every JAR')
    return rows


def reassess_main(argv):
    p=argparse.ArgumentParser(description='V5.3: correct encoded paths, merge catalogue labels and compare evidence policies; no JAR access.')
    p.add_argument('--repo',type=Path,required=True,help='website repo with generated schema-4 core data')
    p.add_argument('--runs',type=Path,nargs='+',required=True,help='original pipeline results directories (with raw evidence CSVs)')
    p.add_argument('--paths-csv',type=Path,help='optional verified SHA-256/path CSV or CSV.gz from other source paths')
    p.add_argument('--advanced-followup',type=Path,help='results directory of the complete advanced follow-up run; join advanced evidence by verified SHA-256')
    p.add_argument('--output',type=Path,required=True,help='new directory for compact CSV.gz and audit reports')
    p.add_argument('--path-policy',choices=['weighted','conservative'],default='weighted',help='weighted retains strongly supported preferences; conservative reproduces V5.2')
    a=p.parse_args(argv);target=a.output.resolve()
    revision='V5.3' if a.path_policy=='weighted' else 'V5.2'
    output_name='resolution-'+revision.lower()+'.csv.gz'
    if target.exists():p.error('output directory already exists')
    if not target.parent.is_dir():p.error('output parent must exist')
    if len(set(r.resolve() for r in a.runs))!=len(a.runs):p.error('duplicate run directory')
    followups=read_advanced_followup(a.advanced_followup); used_followups=set()
    hashes,hints,path_stats=catalogue_paths(a.repo,a.paths_csv)
    print(f'Catalogue: {len(hashes):,} hashes; {len(hints):,} with recognized path labels',flush=True)
    seen=set();stats=collections.Counter();trans=collections.Counter();prefs=collections.Counter();statuses=collections.Counter(); conflicts=collections.Counter(); conflict_tiers=collections.Counter()
    with tempfile.TemporaryDirectory(prefix='.v53-',dir=target.parent) as tmp:
        stage=Path(tmp)/'output';stage.mkdir()
        with (stage/output_name).open('wb') as binary, gzip.GzipFile(fileobj=binary,filename='',mode='wb',mtime=0) as zipped, io.TextIOWrapper(zipped,encoding='utf-8',newline='') as f, (stage/'changes.csv').open('w',encoding='utf-8',newline='') as audit, (stage/'advanced_followup.csv').open('w',encoding='utf-8',newline='') as followup:
            w=csv.DictWriter(f,fieldnames=PUBLIC_FIELDS);w.writeheader()
            fields=['sha256','path','old_preferred','corrected_preferred','new_preferred','old_candidates','new_candidates','old_status','new_status','encoded_path_corrected','path_evidence','new_flags','corrected_evidence_tier','conservative_preferred','conflict_strength']
            aw=csv.DictWriter(audit,fieldnames=fields);aw.writeheader()
            fw=csv.DictWriter(followup,fieldnames=['sha256','path','results_directory']);fw.writeheader()
            for root in a.runs:
                with ExitStack() as stack:
                    streams=EvidenceStreams(stack,root)
                    src=csv.DictReader(stack.enter_context((root/'combined_v5.csv').open(encoding='utf-8-sig',newline='')))
                    for old in src:
                        sha=old['sha256']
                        if sha not in hashes or sha in seen: raise ValueError(f'Unexpected or duplicate scan SHA: {sha}')
                        seen.add(sha)
                        corrected,changed,before=correct_old_path(old,streams,followups.get(sha))
                        paths=hints.get(sha,{})
                        if sha in followups:
                            used_followups.add(sha)
                            previous=(apply_weighted_path_evidence(before,paths)[0] if a.path_policy=='weighted' else apply_path_evidence(before,paths))
                            stats['advanced_followup_merged']+=1
                            stats['advanced_followup_partial']+=followups[sha]['scan_status']=='partial'
                        conservative=apply_path_evidence(corrected,paths)
                        reason=conflict_strength(corrected,paths)
                        new=apply_weighted_path_evidence(corrected,paths)[0] if a.path_policy=='weighted' else conservative
                        if sha in followups:
                            stats['advanced_followup_display_delta']+=int(bool(json.loads(new['v5_display_candidates'])))-int(bool(json.loads(previous['v5_display_candidates'])))
                            stats['advanced_followup_preferred_delta']+=int(bool(new['v5_preferred_display_candidate']))-int(bool(previous['v5_preferred_display_candidate']))
                        cp=conservative['v5_preferred_display_candidate']
                        stats['conservative_preferred']+=bool(cp)
                        stats['weighted_preferences_retained']+=bool(new['v5_preferred_display_candidate'] and not cp)
                        if reason:
                            conflicts[reason]+=1
                            conflict_tiers[corrected['v5_evidence_tier']]+=1
                        w.writerow({k:new[k] for k in PUBLIC_FIELDS})
                        op=old['v5_preferred_display_candidate'];np=new['v5_preferred_display_candidate']
                        oc=json.loads(old['v5_display_candidates']);nc=json.loads(new['v5_display_candidates'])
                        stats['rows']+=1;stats['encoded_path_rows_corrected']+=changed;stats['path_label_rows']+=bool(paths)
                        stats['old_preferred']+=bool(op);stats['new_preferred']+=bool(np)
                        stats['old_display_coverage']+=bool(oc);stats['new_display_coverage']+=bool(nc)
                        stats['preferred_added']+=bool(np and not op);stats['preferred_withdrawn']+=bool(op and not np)
                        stats['preferred_changed_to_other']+=bool(op and np and op!=np)
                        new_flags=json.loads(new['v5_flags'])
                        needs_advanced='v52_advanced_not_available_after_path_correction' in new_flags
                        stats['advanced_not_available_after_correction']+=needs_advanced
                        if needs_advanced:fw.writerow(dict(sha256=sha,path=old['path'],results_directory=str(root)))
                        stats['encoded_preference_removed_or_changed']+=bool(changed and op and op!=before['v5_preferred_display_candidate'])
                        stats['path_only_candidates']+=('v52_path_only_candidate' in new_flags)
                        stats['path_disagreements']+=('v52_path_display_disagreement' in new_flags)
                        stats['path_agrees_with_preference']+=('v52_path_supports_preference' in new_flags)
                        if np:prefs[np]+=1
                        statuses[new['v5_status']]+=1;trans[(old['v5_status'],new['v5_status'])]+=1
                        if changed or paths:
                            evidence={d:sorted([list(x) for x in ps]) for d,ps in sorted(paths.items())}
                            aw.writerow(dict(sha256=sha,path=old['path'],old_preferred=op,corrected_preferred=corrected['v5_preferred_display_candidate'],new_preferred=np,old_candidates=old['v5_display_candidates'],new_candidates=new['v5_display_candidates'],old_status=old['v5_status'],new_status=new['v5_status'],encoded_path_corrected=str(changed).lower(),path_evidence=v5.dump(evidence),new_flags=new['v5_flags'],corrected_evidence_tier=corrected['v5_evidence_tier'],conservative_preferred=cp,conflict_strength=reason))
                        if stats['rows']%50000==0: print(f'Reinterpreted {stats["rows"]:,}/{len(hashes):,}',flush=True)
        if seen!=hashes:raise ValueError(f'Missing {len(hashes-seen):,} catalogue hashes')
        if a.advanced_followup and (used_followups!=set(followups) or stats['advanced_not_available_after_correction']):
            raise ValueError('Follow-up hash set must exactly cover all outstanding advanced scans')
        report=dict(analysis_revision=revision,path_policy=a.path_policy,**stats,conflict_strength_counts=dict(conflicts),conflict_evidence_tiers=dict(conflict_tiers),path_source_counts=path_stats,preferred_counts=dict(prefs),statuses=dict(statuses),transitions=[{'from':x,'to':y,'count':n} for (x,y),n in sorted(trans.items())],catalogue_manifest_sha256=sha_file(a.repo/'data/manifest.json'),output_sha256=sha_file(stage/output_name))
        if a.advanced_followup:
            report.update(advanced_followup_sha256=sha_file(a.advanced_followup/'advanced.csv'), scanner_version=VERSION)
        (stage/'summary.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        stage.rename(target)
    print(json.dumps(report,indent=2));print('Saved:',target)


def main():
    global LEGACY_PATH_PARSER
    if len(sys.argv)>1 and sys.argv[1]=='reassess':
        reassess_main(sys.argv[2:]);return
    if len(sys.argv)>1 and sys.argv[1]=='_batch':
        work=Path(sys.argv[2]);cfg=json.loads((work/'run.json').read_text());_configure_jar_limit(cfg['max_jar_mib']);LEGACY_PATH_PARSER=cfg.get('legacy_path_parser',False);run_batch(work,int(sys.argv[3]),cfg);return
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version',action='version',version=VERSION)
    p.add_argument('root',type=Path,help='extracted JAR directory')
    p.add_argument('--output','--work-dir',dest='work_dir',type=Path,required=True,help='new output directory, separate from JAR root')
    p.add_argument('--baseline',type=Path,help='optional existing CSV with path and SHA-256 columns; use for reproducible tests')
    p.add_argument('--limit',type=int,help='first N baseline rows, or random N paths when discovering')
    p.add_argument('--seed',type=int,default=42);p.add_argument('--batch-size',type=int,default=250)
    p.add_argument('--workers',type=int,default=4,help='number of independent subprocesses')
    p.add_argument('--deep',choices=['all','targeted','unknown','none'],default='all',help='deep analysis policy; all reproduces full evidence, targeted skips unflagged strong graphics/metadata, unknown scans only rows without a preferred candidate')
    p.add_argument('--advanced',choices=['all','unresolved','unknown','none'],default='unresolved',help='advanced analysis policy; unresolved reproduces the V5 sample selection')
    p.add_argument('--max-jar-mib',type=int,choices=[64,128],default=64,help='outer JAR size limit only (default: 64 MiB)')
    p.add_argument('--skip-inventory-errors',action='store_true',help='explicitly exclude missing, unreadable or oversized inventory paths; record all in inventory_exclusions.csv')
    p.add_argument('--legacy-path-parser',action='store_true',help='reproduce original V5.1 scan before V5.2 reassessment')
    p.add_argument('--model-map',type=Path);p.add_argument('--resume',action='store_true');p.add_argument('--prepare-only',action='store_true')
    a=p.parse_args();_configure_jar_limit(a.max_jar_mib);root=a.root.resolve();work=a.work_dir.resolve()
    if not root.is_dir() or min(a.workers,a.batch_size)<1 or (a.limit is not None and a.limit<1):p.error('invalid root or numeric option')
    if work.is_relative_to(root) or root.is_relative_to(work):p.error('work directory must be separate from JAR root')
    settings=dict(root=str(root),legacy_path_parser=a.legacy_path_parser,max_jar_mib=a.max_jar_mib,skip_inventory_errors=a.skip_inventory_errors,deep=a.deep,advanced=a.advanced,batch_size=a.batch_size,baseline=str(a.baseline.resolve()) if a.baseline else None,baseline_sha256=sha_file(a.baseline) if a.baseline else None,limit=a.limit,seed=a.seed,models=load_models(a.model_map),code=code_fingerprint())
    # POSIX file lock prevents two launchers using the same work directory.
    import fcntl
    if not a.resume:work.mkdir(parents=True,exist_ok=False)
    elif not work.is_dir():p.error('resume directory missing')
    with (work/'run.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:p.error('another launcher is running')
        if a.resume:
            cfg=json.loads((work/'run.json').read_text())
            if {k:v for k,v in cfg.items() if k!='inventory'}!=settings:p.error('resume settings or code differ; repeat original options (workers may change)')
            if sha_file(work/'inventory_paths.csv')!=cfg['inventory']['aliases_sha256']:p.error('inventory changed')
            if sha_file(work/'inventory_exclusions.csv')!=cfg['inventory']['exclusions_sha256']:p.error('inventory exclusions changed')
        else:
            for sub in ('batches','completed','logs'):(work/sub).mkdir()
            cfg={**settings,'inventory':create_inventory(a,work,root)};atom_json(work/'run.json',cfg)
        if a.prepare_only:return
        execute(work,cfg,a.workers);merge(work,cfg)

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:sys.exit('Interrupted. Completed batches retained; use --resume.')
