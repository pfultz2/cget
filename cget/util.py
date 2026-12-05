import click, os, sys, shutil, json, six, hashlib, ssl, codecs, errno, struct, locale, select, time

try:
    import pty, fcntl, termios
except ImportError:
    pty = None

if os.name == 'nt':
    import msvcrt, _winapi

if sys.version_info[0] < 3:
    try:
        import contextlib
        import lzma
    except:
        try:
            from backports import lzma
        except:
            pass
import tarfile, zipfile

if os.name == 'posix' and sys.version_info[0] < 3:
    import subprocess32 as subprocess
else:
    import subprocess

from six.moves.urllib import request, error

from cget import display

def to_bool(value):
    x = str(value).lower()
    if x in ("no",  "n", "false", "f", "0", "0.0", "", "none", "[]", "{}"): return False
    return True

USE_SYMLINKS=to_bool(os.environ.get('CGET_USE_SYMLINKS', (os.name == 'posix')))
USE_CMAKE_TAR=to_bool(os.environ.get('CGET_USE_CMAKE_TAR', True))

__CGET_DIR__ = os.path.dirname(os.path.realpath(__file__))

def cget_dir(*args):
    return os.path.join(__CGET_DIR__, *args)

def is_string(obj):
    return isinstance(obj, six.string_types)

def quote(s):
    return json.dumps(s)

class BuildError(Exception):
    def __init__(self, msg=None, data=None):
        self.msg = msg
        self.data = data
    def __str__(self):
        if None: return "Build failed"
        else: return self.msg

def ensure_exists(f):
    if not f:
        raise BuildError("Invalid file path")
    if not os.path.exists(f):
        raise BuildError("File does not exists: " + f)

def can(f):
    try:
        f()
        return True
    except:
        return False

def try_until(*args):
    for arg in args[:-1]:
        try:
            arg()
            return
        except:
            pass
    try:
        args[-1]()
    except:
        raise

def write_to(file, lines):
    content = list((line + "\n" for line in lines))
    if (len(content) > 0):
        with open(file, 'w') as f:
            f.writelines(content)

def read_json(file, default=None):
    if not os.path.exists(file):
        return default
    with open(file) as f:
        return json.load(f)

def write_json(file, data):
    with open(file, 'w') as f:
        json.dump(data, f)

def mkdir(p):
    if not os.path.exists(p): os.makedirs(p)
    return p

def mkfile(d, file, content, always_write=True):
    mkdir(d)
    p = os.path.join(d, file)
    if not os.path.exists(p) or always_write:
        write_to(p, content)
    return p

def ls(p, predicate=lambda x:True):
    if os.path.exists(p):
        return (d for d in os.listdir(p) if predicate(os.path.join(p, d)))
    else:
        return []

def get_app_dir(*args):
    return os.path.join(click.get_app_dir('cget'), *args)

def get_cache_path(*args):
    return get_app_dir('cache', *args)

def adjust_path(p):
    # Prefixing path to avoid problems with long paths on windows
    if 'nt' in os.name and os.path.isabs(p) and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p

def add_cache_file(key, f):
    mkdir(get_cache_path(key))
    shutil.copy2(f, get_cache_path(key, os.path.basename(f)))

def get_cache_file(key):
    p = get_cache_path(key)
    if os.path.exists(p):
        return os.path.join(p, next(ls(p)))
    else:
        return None

def delete_dir(path):
    if path is not None and os.path.exists(path): shutil.rmtree(adjust_path(path))

def symlink_dir(src, dst):
    for root, dirs, files in os.walk(src):
        all_files = (
            file
            for x in [dirs, files]
            for file in x
            if os.path.islink(os.path.join(root, file)) or os.path.isfile(os.path.join(root, file))
        )
        for file in all_files:
            path = os.path.relpath(root, src)
            d = os.path.join(dst, path)
            mkdir(d)
            relpath = os.path.relpath(os.path.join(root, file), d)
            try:
                os.symlink(relpath, os.path.join(d, file))
            except:
                raise BuildError("Failed to link: {} -> {}".format(os.path.join(root, file), os.path.join(d, file)))

def copy_dir(src, dst):
    for root, dirs, files in os.walk(src):
        for file in files:
            path = os.path.relpath(root, src)
            d = os.path.join(dst, path)
            mkdir(d)
            src_file = os.path.join(root, file)
            shutil.copy2(adjust_path(src_file), os.path.join(d, file))

def readlink(file):
    f = os.readlink(file)
    if not os.path.isabs(f):
        f = os.path.normpath(os.path.join(os.path.dirname(file), f))
    return f

def rm_symlink(file):
    if os.path.islink(file):
        f = readlink(file)
        if not os.path.exists(f): os.remove(file)

def rm_symlink_in(file, prefix):
    if os.path.islink(file):
        f = readlink(file)
        if f.startswith(prefix):
            os.remove(file)

def rm_symlink_dir(d):
    for root, dirs, files in os.walk(d):
        for file in files:
            rm_symlink(os.path.join(root, file))

def rm_symlink_from(d, prefix):
    for root, dirs, files in os.walk(prefix):
        if not root.startswith(d):
            for file in files:
                rm_symlink_in(os.path.join(root, file), d)

def rm_dup_dir(d, prefix, remove_both=True):
    for root, dirs, files in os.walk(d):
        for file in files:
            fullpath = os.path.join(root, file)
            relpath = os.path.relpath(fullpath, d)
            if '..' in relpath:
                raise BuildError('Trying to remove link outside of prefix directory: ' + relpath)
            os.remove(os.path.join(prefix, relpath))
            if remove_both: os.remove(fullpath)

def rm_empty_dirs(d):
    has_files = False
    for x in os.listdir(d):
        p = os.path.join(d, x)
        if os.path.isdir(p) and not os.path.islink(p):
            # Always recurse; `or` would short-circuit and skip removing this
            # subdir once a non-empty sibling has set has_files.
            if rm_empty_dirs(p): has_files = True
        else:
            has_files = True
    if not has_files: os.rmdir(d)
    return has_files

def get_dirs(d):
    return (os.path.join(d,o) for o in os.listdir(d) if os.path.isdir(os.path.join(d,o)))

def copy_to(src, dst_dir):
    target = os.path.join(dst_dir, os.path.basename(src))
    if os.path.isfile(src): shutil.copyfile(src, target)
    else: shutil.copytree(src, target)
    return target

def symlink_to(src, dst_dir):
    target = os.path.join(dst_dir, os.path.basename(src))
    os.symlink(src, target)
    return target

def url_retrieve(url, filename, reporthook=None, context=None):
    # Replacement for the removed urllib FancyURLopener.retrieve (gone in
    # Python 3.14) that still supports a custom SSL context and a reporthook.
    block_size = 1024 * 8
    response = request.urlopen(url, context=context)
    try:
        total_size = int(response.headers.get("Content-Length", -1))
        count = 0
        if reporthook: reporthook(count, block_size, total_size)
        with open(filename, 'wb') as out:
            while True:
                block = response.read(block_size)
                if not block: break
                out.write(block)
                count += 1
                if reporthook: reporthook(count, block_size, total_size)
    finally:
        response.close()

def download_to(url, download_dir, insecure=False):
    name = url.split('/')[-1]
    file = os.path.join(download_dir, name)
    display.info("Downloading [bold]{}[/bold]".format(url))
    with display.create_download_progress() as progress:
        task = progress.add_task(name, total=None)
        def hook(count, block_size, total_size):
            if total_size > 0:
                progress.update(task, total=total_size, completed=min(count * block_size, total_size))
            else:
                progress.update(task, completed=count * block_size)
        context = None
        if insecure: context = ssl._create_unverified_context()
        try:
            url_retrieve(url, file, reporthook=hook, context=context)
        except error.HTTPError as e:
            raise BuildError("Download failed with error {0} for: {1}".format(e.code, url))
        if progress.tasks[0].total is not None:
            progress.update(task, completed=progress.tasks[0].total)
    if not os.path.exists(file):
        raise BuildError("Download failed for: {0}".format(url))
    return file

def transfer_to(f, dst, copy=False):
    if USE_SYMLINKS and not copy: return symlink_to(f, dst)
    else: return copy_to(f, dst)

def retrieve_url(url, dst, copy=False, insecure=False, hash=None):
    remote = not url.startswith('file://')
    # Retrieve from cache
    if remote and hash:
        f = get_cache_file(hash.replace(':', '-'))
        if f: return f
    f = download_to(url, dst, insecure=insecure) if remote else transfer_to(url[7:], dst, copy=copy)
    if os.path.isfile(f) and hash:
        with display.status("Computing hash..."):
            result = check_hash(f, hash)
        if result:
            if remote: add_cache_file(hash.replace(':', '-'), f)
        else:
            raise BuildError("Hash doesn't match for {0}: {1}".format(url, hash))
    return f

def extract_ar(archive, dst, *kwargs):
    if sys.version_info[0] < 3 and archive.endswith('.xz'):
        with contextlib.closing(lzma.LZMAFile(archive)) as xz:
            with tarfile.open(fileobj=xz, *kwargs) as f:
                abs_dst = os.path.abspath(dst)
                for member in f.getmembers():
                    member_path = os.path.abspath(os.path.join(dst, member.name))
                    if os.path.commonprefix([abs_dst, member_path]) != abs_dst:
                        raise Exception("Attempted Path Traversal in Tar File")
                f.extractall(dst)
    elif archive.endswith('.zip'):
        with zipfile.ZipFile(archive,'r') as f:
            f.extractall(dst)
    elif tarfile.is_tarfile(archive):
        if USE_CMAKE_TAR:
            cmd([which('cmake'), '-E', 'tar', 'xzf', os.path.abspath(archive)], cwd=dst)
        else:
            tarfile.open(archive, *kwargs).extractall(dst)
    else:
        # Treat as a single source file
        d = os.path.join(dst, 'header')
        mkdir(d)
        copy_to(archive, d)

def hash_file(f, t):
    h = hashlib.new(t)
    h.update(open(f, 'rb').read())
    return h.hexdigest()

def check_hash(f, hash):
    t, h = hash.lower().split(':')
    return hash_file(f, t) == h

def is_executable(filepath):
    if not os.path.isfile(filepath):
        return False

    if sys.platform == 'win32':
        pathext = os.environ.get('PATHEXT', '').split(';')
        return os.path.splitext(filepath)[1].upper() in [e.upper() for e in pathext]
    else:
        return os.access(filepath, os.X_OK)

def which(p, paths=None, throws=True):
    exes = [p+x for x in ['', '.exe', '.bat']]
    for dirname in list(paths or [])+os.environ['PATH'].split(os.pathsep):
        for exe in exes:
            candidate = os.path.join(os.path.expanduser(dirname), exe)
            if is_executable(candidate):
                return candidate
    if throws: raise BuildError("Can't find file %s" % p)
    else: return None

def merge(*args):
    result = {}
    for d in args:
        result.update(dict(d or {}))
    return result

def flat(*args):
    for arg in args:
        for x in arg:
            for y in x: yield y

def yield_from(f):
    @six.wraps(f)
    def g(*args, **kwargs):
        return flat(f(*args, **kwargs))
    return g

def popen_pty(args, size, **kwargs):
    master, slave = pty.openpty()
    try:
        rows, columns = size
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))
        child = subprocess.Popen(args, stdout=slave, stderr=slave, **kwargs)
    except:
        os.close(master)
        raise
    finally:
        os.close(slave)
    return child, os.fdopen(master, 'rb', buffering=0)

def popen_pipe(args, **kwargs):
    child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0, **kwargs)
    return child, child.stdout

def has_output(f, timeout):
    if os.name != 'nt': return bool(select.select([f], [], [], timeout)[0])
    # select doesn't support pipes on Windows
    deadline = time.time() + timeout
    while True:
        try:
            if _winapi.PeekNamedPipe(msvcrt.get_osfhandle(f.fileno()), 0)[0] > 0: return True
        except OSError:
            # The pipe is closed, so a read will report the end of the output
            return True
        if time.time() >= deadline: return False
        time.sleep(0.01)

def read_output(f, child):
    while True:
        # Checked before looking for output, so that once the command has
        # exited everything it wrote is already available to read
        exited = child.poll() is not None
        if has_output(f, 0 if exited else 0.1):
            try:
                data = f.read(65536)
            except OSError as e:
                # Linux reports EIO on a pty once the child has closed its end
                if e.errno != errno.EIO: raise
                return
            if not data: return
            yield data
        elif exited:
            # A background process started by the command can keep the output
            # open long after the command exits, so don't wait for it to close
            return

def locale_codeset(env):
    for name in ('LC_ALL', 'LC_CTYPE', 'LANG'):
        if env.get(name):
            return locale.normalize(env[name]).partition('.')[2].partition('@')[0]
    return ''

def output_encoding(env):
    # Console programs on Windows write in the console's output code page, even to a pipe
    if os.name == 'nt': name = os.device_encoding(1) or locale.getpreferredencoding(False)
    else: name = locale_codeset(env)
    try:
        encoding = codecs.lookup(name).name
    except LookupError:
        return 'utf-8'
    # An ASCII locale says nothing about bytes above 127, which are most likely UTF-8
    if encoding == 'ascii': return 'utf-8'
    return encoding

def cmd_window(args, env, height, **kwargs):
    with display.OutputWindow(height) as window:
        # A pty keeps the colors that tools only emit when writing to a terminal
        if pty: child, output = popen_pty(args, window.terminal_size(), env=env, **kwargs)
        else: child, output = popen_pipe(args, env=env, **kwargs)
        decoder = codecs.getincrementaldecoder(output_encoding(env))(errors='replace')
        if child.stdin is not None:
            child.stdin.close()
        with output:
            for data in read_output(output, child):
                window.write(data if isinstance(data, six.text_type) else decoder.decode(data))
        child.wait()
    if child.returncode != 0: window.print_all()
    return child.returncode

def cmd(args, env=None, capture=None, window_height=0, **kwargs):
    e = merge(os.environ, env)
    out = (None, None)
    if window_height > 0 and not capture and display.can_show_window():
        returncode = cmd_window(args, e, window_height, **kwargs)
    else:
        c = capture or ''
        stdout = None
        stderr = None
        if c == 'out' or c == 'all': stdout = subprocess.PIPE
        if c == 'err' or c == 'all': stderr = subprocess.PIPE
        child = subprocess.Popen(args, stdout=stdout, stderr=stderr, env=e, **kwargs)
        out = child.communicate()
        returncode = child.returncode
    if returncode != 0:
        raise BuildError(msg='Command failed: ' + str(args), data=e)
    return out

def as_list(x):
    if is_string(x): return [x]
    else: return list(x)

def to_define_dict(xs):
    result = {}
    for x in xs:
        if '=' in x:
            p = x.split('=', 1)
            result[p[0]] = p[1]
        else:
            result[x] = ''
    return result

def as_dict_str(d):
    result = {}
    for x in d:
        result[x] = str(d[x])
    return result

def actual_path(path, start=None):
    if os.path.isabs(path):
        return path
    return os.path.normpath(os.path.join(start or os.getcwd(), os.path.expanduser(path)))

class Commander:
    def __init__(self, paths=None, env=None, verbose=False):
        self.paths = paths
        self.env = env
        self.verbose = verbose

    def _get_paths_env(self):
        if self.paths is not None:
            return { 'PATH': os.pathsep.join(list(self.paths)+[os.environ['PATH']]) }
        else: return None

    def _cmd(self, name, args=None, options=None, env=None, **kwargs):
        exe = which(name, self.paths)
        option_args = ["{0}={1}".format(key, value) for key, value in six.iteritems(options or {})]
        c = [exe] + option_args + as_list(args or [])
        if self.verbose: display.verbose(' '.join(c))
        return cmd(c, env=as_dict_str(merge(self.env, self._get_paths_env(), env)), **kwargs)

    def __getattr__(self, name):
        c = name.replace('_', '-')
        def f(*args, **kwargs):
            return self._cmd(c, *args, **kwargs)
        return f

    def __getitem__(self, name):
        def f(*args, **kwargs):
            return self._cmd(name, *args, **kwargs)
        return f

    def __contains__(self, name):
        exe = which(name, self.paths, throws=False)
        return exe is not None
