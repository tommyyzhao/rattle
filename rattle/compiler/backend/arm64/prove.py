"""prove.py STEP CRATE...   STEP: logic | iface | contracts | theorem | theorems"""
import fcntl,os,sys,subprocess,hashlib,time,tempfile,shutil
from concurrent.futures import ThreadPoolExecutor
# Proves single crates of the arm64 backend, with a native compiler: RATTLE=... prove.py STEP CRATE...
S=os.path.realpath(os.path.dirname(os.path.abspath(__file__))+'/../../../..'); P=S+'/port-macos'; R=os.environ.get('RATTLE',P+'/build/rattle-a64')
from layer import lay_out
import logic
# verdict.py imports the same locked driver to recover missing library proofs.
step,*names=sys.argv[1:] if __name__ == '__main__' else ['none']
out=os.environ.get('OUT',P+('/build/proved' if logic.TARGET=='aarch64-macos' else '/build/proved-x86'))
os.makedirs(out, exist_ok=True)
# Two drivers can otherwise delete the same prerequisite cache while one
# compiler is writing it. Workers of the same invocation still run together.
cache_lock = open(os.path.join(out, '.proof.lock'), 'a')
fcntl.flock(cache_lock, fcntl.LOCK_EX)
tree = lay_out()
ARM=logic.TARGET=='aarch64-macos' 
C={l.split()[0]:l.split()[1:] for l in open(P+'/seed/crates.txt')}
# The arm64 tree's own crates, and what it leaves out.
if ARM:
    C['arm64_theory']=['compiler/backend/arm64/theory/src/lib.rt','core','os','access','heap','global','alloc','std','std_lemmas','goal_lemmas','limits','base','object','assembler']
    # On this branch the interface's processor is arm64, and nothing rests on the proof about x86's.
    for n in('o3_interface','runtime_theory','x64_linking'): C[n].remove('assembler_theory')
    # These say what x86's bytes are, and what its processor and a process of its Linux do, so only the x86
    # compiler's proofs have them. The proofs about the runtime will come back once they have an arm64 process.
    X86S={'parts','x64_performs','x86_processor','x64_encode','linux','runtime_theory','x64_linking'}
    # A crate whose code uses one of them, as `flat` uses `x64_encode`, or whose logic does, keeps it.
    def uses(n,d):
        # The crate's own folders, in the target's tree: the overlay replaces some of upstream's files, and other
        # crates can sit inside a crate's folder.
        base=os.path.dirname(os.path.dirname(C[n][0])).removeprefix('build/')
        said={'.rt':rf'(?<!::)\b{d}::','.antt':rf'\bRattle\.{d}\.'}
        return any(re.search(said[e],open(os.path.join(q,f)).read()) for k in('src','specs','lemmas','proofs') for q,_,ff in os.walk(f'{tree}/{base}/{k}',followlinks=True) for f in ff for e in said if f.endswith(e))
    import re
    for n in C: C[n]=[C[n][0]]+[d for d in C[n][1:] if d not in X86S or uses(n,d)]
    C['o3_interface'].insert(C['o3_interface'].index('assembler')+1,'arm64_theory')
    C['arm64_linking']=['compiler/backend/arm64/linking/src/lib.rt','core','layout','tables','table_linking','table_listings','x64_refinement','x64_backend','o3_interface','linked','object','assembler','arm64_theory','base','mir','std']
    C['arm64_witness']=['compiler/backend/arm64/witness/src/lib.rt',*C['arm64_linking'][1:-3],'arm64_linking','base','mir','std']
    C['arm64_loading']=['compiler/backend/arm64/loading/src/lib.rt',*C['arm64_linking'][1:-3],'link','arm64_linking','base','mir','std']
    C['codegen'].insert(C['codegen'].index('base'),'arm64_loading')
    C['arm64_macho_reads']=['compiler/backend/arm64/macho/reads/src/lib.rt','core','object','base','goal_lemmas','std_lemmas','limits','pool','link','std','arm64_macho']
    C['arm64_hosted']=['compiler/backend/arm64/hosted/src/lib.rt','core','x64','machine','x64_theory','assembler','arm64_theory','object','goal_lemmas','std_lemmas','std']
    C['arm64_performs']=['compiler/backend/arm64/performs/src/lib.rt','core','x64','machine','x64_theory','assembler','arm64_theory','object','std']
libs=logic.libraries()  # those that the compiler is built with come first
b='compiler/backend/'
libs+=[(n,p+'/src') for n,p in [('RattleBehavior',b+'refinement/behavior'),('RattleInstances',b+'refinement/instances'),('RattleFunction',b+'refinement/function'),('RattleThreads',b+'refinement/threads'),('RattleUsable',b+'abi/layout/usable'),('RattleTables',b+'abi/tables/model'),('RattleTableRuntime',b+'abi/tables/runtime'),('RattleTableAssembly',b+'abi/tables/assembly'),('RattleTableCache',b+'abi/tables/cache'),('RattleLists','compiler/base/lists'),('RattleLemmas','compiler/lemmas'),('Arm64',b+'arm64/model')]]
if ARM: libs+=[('Arm64Process',b+'arm64/process/src')]  # a macOS process; it names macOS's calls
libs+=[('X86','../x86-model/x86/antt/X86'),('X86User','../x86-model/x86-user/antt/X86User')]+[('RattleX86'+n.capitalize(),b+'refinement/model/'+n+'/src') for n in('words','arithmetic','floats','decoding','execution','instructions','process')]
libs+=[('RattleMirOptimizer','compiler/backend/passes/common/theory/src'),('RattleTameRoutines','compiler/backend/passes/common/routines/src'),('RattlePruning','compiler/backend/passes/prune/theory/src'),('RattlePlans','compiler/backend/passes/optimize/plans/src'),('RattleStaticReads','compiler/backend/passes/statics/theory/src'),('RattleOneThread','compiler/backend/passes/atomics/theory/src'),('RattleRecursion','compiler/backend/passes/recursion/theory/src'),('RattleSpecializer','compiler/backend/passes/quick-specialize/theory/src')]  # the optimizer's
def hashes(): open(out+'/hashes','w').write(logic.hashes(tree,required=True)+''.join(logic.line(tree,n,p,required=True) for n,p in libs[len(logic.libraries()):]))
L=['--logic-hashes',out+'/hashes']+[w for n,p in libs for w in('--logic',f'{n}={p}')]
def closure(n,s=None):
    s=[] if s is None else s
    for d in C[n][1:]:
        if d not in s:
            closure(d,s)
            s.append(d)
    return s
lib='core,os,access,heap,global,alloc,std'
import re
# A crate's folder. What is generated has its specs and proofs in the sources.
def folder(n): return os.path.dirname(os.path.dirname(C[n][0])).removeprefix('build/')
def unproved(n):
    f=f'{tree}/{folder(n)}/BUILD.bazel'; m=re.search(r'\n    unproved = \[(.*?)\]',open(f).read(),re.S)
    return [w for x in re.findall(r'"([^"]+)"',m[1]) for w in('--unproved-module',x)] if m else []
# Upstream's proofs about a process of x86's Linux. They wait for an arm64 one, and nothing here may use them, so
# they are left out with the lines that name them. `arm64_linking` and `arm64_loading` stand in for what's needed.
WAITS={'runtime_theory':'*','x64_linking':'Compiled Functions Holes Loads Locals Recipes Runtime Serving Statics Stubs Tables Theorem Values Words'.split(),
       'codegen':['AnyClaim']}
if not ARM: WAITS={}
def waits(n,rel): return n in WAITS and (WAITS[n]=='*' or rel.split('/')[0].removesuffix('.antt') in WAITS[n])
def without_waiting(n,path):
    f=f'{out}/{n}.Lemmas.antt'
    t=''.join(l for l in open(path) if not(l.startswith('pub mod ') and waits(n,l.split()[2])))
    if not os.path.exists(f) or open(f).read()!=t: open(f,'w').write(t)
    return f
def antt(opt,n,which):
    base=folder(n); r=[]
    for d,pre in which:
        for q,_,ff in os.walk(f'{tree}/{base}/{d}'):
            for f in sorted(ff):
                if f.endswith('.antt'):
                    full=os.path.join(q,f); rel=os.path.relpath(full,f'{tree}/{base}/{d}')
                    if opt=='P-impls' and not(rel=='Impls.antt' or rel.startswith('Impls/')): continue
                    key='../proofs/'+rel if opt=='P-impls' else pre+rel
                    if waits(n,rel.removeprefix('Lemmas/') if d=='specs' and rel.startswith('Lemmas/') else rel) and (d=='lemmas' or rel.startswith('Lemmas/')): continue
                    if d=='specs' and rel=='Lemmas.antt' and n in WAITS: full=without_waiting(n,full)
                    r+=['--antt',f'{key}={os.path.relpath(full,tree)}']
    return r
def run(name,st,args,o):
    # The compiler writes the file in pieces. A partial contract has a new
    # timestamp, and a partial theorem looks present to the verdict driver.
    t=time.time()
    succeeded=False
    try:
        r=subprocess.run([R,st,'--target',logic.TARGET,'--library-crates',lib,'--crate-name',name,'--output',o,*args],cwd=tree,capture_output=True,text=True,pass_fds=(cache_lock.fileno(),))
        succeeded=r.returncode == 0
    finally:
        if not succeeded and st in ('contracts','theorem','typing') and os.path.isfile(o):
            os.remove(o)
    print(f'{name} {st} exit {r.returncode} {time.time()-t:.0f}s',flush=True)
    if r.returncode or r.stderr: open(f'{o}.log','w').write(r.stdout+r.stderr); print((r.stdout+r.stderr)[:int(os.environ.get("SHOW","1500"))],flush=True)
    return r.returncode
def ifs(n): return [w for d in C[n][1:] for w in('--interface',f'{out}/{d}.interface','--codegen-interface',f'{out}/{d}.codegen-interface')]
def positive_setting(name, default):
    value = os.environ.get(name, str(default))
    if not value.isascii() or not value.isdecimal() or int(value) < 1:
        sys.exit(f"{name} must be a positive integer")
    return int(value)

# Parallel theorem checks already share the machine. Avoid multiplying their
# worker count by the thread budget for a single compiler invocation.
def cpu_budget():
    cpus = getattr(os, 'process_cpu_count', os.cpu_count)() or 1
    if hasattr(os, 'sched_getaffinity'):
        cpus = min(cpus, len(os.sched_getaffinity(0)) or 1)
    # A cgroup v2 quota can be smaller than the CPU affinity mask.
    try:
        with open('/sys/fs/cgroup/cpu.max') as limit:
            quota, period = limit.read().split()
        if quota != 'max':
            cpus = min(cpus, max(1, int(quota) // int(period)))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    return cpus

cpus = cpu_budget()
jobs = positive_setting('RATTLE_JOBS', min(4, cpus))
parallel = step == 'theorems' or 'RATTLE_JOBS' in os.environ
threads = str(positive_setting('RATTLE_PROOF_THREADS', 1 if parallel else min(12, cpus)))
def discard(prefixes):
    # OUT may contain spaces. Only remove the named proof outputs and sidecars.
    for entry in os.scandir(out):
        if not any(entry.name == p or (p != 'logic' and entry.name.startswith(p + '.')) for p in prefixes):
            continue
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        else:
            os.unlink(entry.path)

if step=='logic':
    old=open(out+'/hashes').read() if os.path.exists(out+'/hashes') else ''
    hashes()
    if old != open(out+'/hashes').read():
        discard(['logic', *[f'{n}.{kind}' for n in C for kind in ('contracts', 'theorem')]])
    sys.exit(run('checked','logic',['--threads',threads,*L],out+'/logic'))
order=[]
for n in names:
    for d in closure(n)+[n]:
        if d not in order: order.append(d)
if step=='iface':
    for n in order:
        for k in('interface','codegen-interface'):
            if run(n,k,[*ifs(n),C[n][0]],f'{out}/{n}.{k}'): sys.exit(1)
ck=['--checked-logic',out+'/logic']
def cons(n): return [w for d in closure(n) for w in('--contracts',f'{out}/{d}.contracts')]
def file_digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as source:
        for block in iter(lambda: source.read(65536), b''):
            h.update(block)
    return h.digest()

def compiler_identity():
    # The native compiler loads its checker relative to the executable.
    # A checker-only rebuild leaves the compiler's bytes and mtime unchanged.
    checker = os.path.join(os.path.dirname(os.path.realpath(R)), 'libantt_link.dylib')
    return file_digest(R) + (file_digest(checker) if os.path.isfile(checker) else b'')

def contract_inputs(n, compiler, keys):
    # Timestamps alone miss deletions and edits restored by a checkout.
    # Keep theorem-only files here too: rebuilding invalidates the theorem.
    base = folder(n)
    roots = [f'{base}/{d}' for d in ('src', 'specs', 'lemmas', 'proofs')]
    if C[n][0].startswith('build/'):
        roots.append(os.path.dirname(C[n][0]))
    h = hashlib.sha256(compiler)
    h.update(repr((logic.TARGET, C[n], [keys[d] for d in C[n][1:]])).encode())
    build = os.path.join(tree, base, 'BUILD.bazel')
    if os.path.isfile(build):
        h.update(file_digest(build))
    newest = 0
    def walk_error(error):
        if not isinstance(error, FileNotFoundError) or error.filename != root:
            raise error
    for directory in roots:
        root = os.path.join(tree, directory)
        for path, dirs, files in os.walk(root, onerror=walk_error):
            dirs.sort()
            for name in sorted(files):
                full = os.path.join(path, name)
                newest = max(newest, os.path.getmtime(full))
                h.update(os.fsencode(os.path.relpath(full, tree)) + b'\0')
                h.update(file_digest(full))
    return h.digest(), newest

def fresh(n, key, newest):
    f = f'{out}/{n}.contracts'
    if not os.path.isfile(f) or not os.path.isfile(f + '.inputs'):
        return False
    with open(f + '.inputs', 'rb') as stamp:
        if stamp.read(len(key)) != key or stamp.read(len(key) + 1) != file_digest(f):
            return False
    return os.path.getmtime(f) > max([newest, os.path.getmtime(R)] +
                                     [os.path.getmtime(f'{out}/{d}.contracts') for d in closure(n)])
if step=='contracts':
    # A crate that rests on one that failed is skipped; the others go on, and the step fails at the end.
    failed=[]
    compiler = compiler_identity()
    keys = {}
    for n in order:
        if any(d in failed for d in closure(n)): failed.append(n); print(f'{n} contracts skipped',flush=True); continue
        keys[n], newest = contract_inputs(n, compiler, keys)
        if fresh(n, keys[n], newest): continue
        discard([f'{n}.contracts', f'{n}.theorem'])
        if run(n,'contracts',['--threads',threads,*ck,*L,*ifs(n),*cons(n),*antt('S',n,[('specs',''),('lemmas','Lemmas/')]),*antt('P-impls',n,[('proofs','')]),'--untracked',C[n][0]],f'{out}/{n}.contracts'):
            failed.append(n)
        elif contract_inputs(n, compiler, keys)[0] != keys[n]:
            discard([f'{n}.contracts'])
            print(f'{n} contracts inputs changed during compilation', flush=True)
            failed.append(n)
        else:
            with open(f'{out}/{n}.contracts.inputs', 'wb') as stamp:
                stamp.write(keys[n] + file_digest(f'{out}/{n}.contracts'))
        # A fresh contract is consumed directly. Rebuilding it always starts
        # from scratch, so its private elaboration cache cannot be reused.
        discard([f'{n}.contracts.cache'])
    sys.exit(1 if failed else 0)
def theorem(n):
    final=f'{out}/{n}.theorem'
    if os.path.isfile(final): os.remove(final)
    if not all(os.path.isfile(f'{out}/{d}.contracts') for d in closure(n)+[n]):
        print(f'{n} theorem skipped: missing contracts',flush=True)
        return 1
    common=['--threads',threads,*ck,*L]
    args=[*ifs(n),*cons(n),'--contracts',f'{out}/{n}.contracts',*unproved(n),*antt('T',n,[('proofs','')]),'--untracked',C[n][0]]
    if os.path.basename(C[n][0]) not in ('lib.rt','lib.rs'):
        return run(n,'theorem',[*common,*args],final)
    # Like bazel/proofs.bzl, a library must type-check its statics before
    # its theorem can be used. Never publish the intermediate as a theorem.
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        pending=f'{tmp}/{n}.untyped'
        result=run(n,'theorem',[*common,'--then-typing',*args],pending)
        if os.path.isfile(pending+'.log'): os.replace(pending+'.log',final+'.log')
        if result: return result
        return run(n,'typing',[*common,*cons(n),pending],final)

if step=='theorem':
    for n in names:
        if theorem(n): sys.exit(1)
if step=='theorems':
    # Share the source layout and crate graph across all proofs. Retrieve
    # each result so a worker exception cannot be mistaken for success.
    with ThreadPoolExecutor(jobs) as pool:
        results = list(pool.map(theorem, names))
    sys.exit(1 if any(results) else 0)
