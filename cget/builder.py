import os, multiprocessing, six

import cget.util as util
from cget import display

class Builder:
    def __init__(self, prefix, top_dir, exists=False):
        self.prefix = prefix
        self.top_dir = top_dir
        self.build_dir = self.get_path('build')
        self.exists = exists
        self.cmake_original_file = '__cget_original_cmake_file__.cmake'

    def get_path(self, *args):
        return os.path.join(self.top_dir, *args)

    def get_build_path(self, *args):
        return self.get_path('build', *args)

    def get_generator(self):
        cache_file = self.get_build_path('CMakeCache.txt')
        if os.path.exists(cache_file):
            with open(cache_file) as f:
                for line in f:
                    if line.startswith('CMAKE_GENERATOR:'):
                        return line.split('=', 1)[1].strip()
        return None

    def is_make_generator(self):
        # NMake also writes a Makefile, but nmake has no -j option
        generator = self.get_generator()
        if generator is not None:
            return 'Makefiles' in generator and 'NMake' not in generator
        return os.path.exists(self.get_build_path('Makefile'))

    def window_height(self, height=20):
        if self.prefix.verbose: return 0
        return height

    def cmake(self, options=None, use_toolchain=False, **kwargs):
        if use_toolchain: return self.prefix.cmd.cmake(options=util.merge({'-DCMAKE_TOOLCHAIN_FILE': self.prefix.toolchain}, options), **kwargs)
        else: return self.prefix.cmd.cmake(options=options, **kwargs)

    def show_log(self, log):
        if self.prefix.verbose and os.path.exists(log):
            display.console.print(open(log).read())

    def show_logs(self):
        self.show_log(self.get_build_path('CMakeFiles', 'CMakeOutput.log'))
        self.show_log(self.get_build_path('CMakeFiles', 'CMakeError.log'))

    def targets(self):
        out = None
        try:
            out, err = self.cmake(args=['--build', self.build_dir, '--target', 'help'], capture='out')
        except:
            pass
        for line in (out or '').splitlines():
            if line.startswith(six.b('... ')):
                yield line[4:]

    def fetch(self, url, hash=None, copy=False, insecure=False):
        self.prefix.log("fetch:", url)
        if insecure: url = url.replace('https', 'http')
        f = util.retrieve_url(url, self.top_dir, copy=copy, insecure=insecure, hash=hash)
        if os.path.isfile(f):
            with display.status("Extracting archive..."):
                util.extract_ar(archive=f, dst=self.top_dir)
        return next(util.get_dirs(self.top_dir))

    def configure(self, src_dir, defines=None, generator=None, install_prefix=None, test=True, variant=None):
        display.phase("Configuring")
        util.mkdir(self.build_dir)
        args = [
            src_dir, 
            '-DCGET_CMAKE_DIR={}'.format(util.cget_dir('cmake')), 
            '-DCGET_CMAKE_ORIGINAL_SOURCE_FILE={}'.format(os.path.join(src_dir, self.cmake_original_file))
        ]
        for d in defines or []:
            args.append('-D{0}'.format(d))
        if generator is None: generator = os.environ.get('CGET_DEFAULT_GENERATOR')
        if generator: args = ['-G', generator] + args
        if self.prefix.verbose: args.extend(['-DCMAKE_VERBOSE_MAKEFILE=On'])
        if test: args.extend(['-DBUILD_TESTING=On'])
        else: args.extend(['-DBUILD_TESTING=Off'])
        args.extend(['-DCMAKE_BUILD_TYPE={}'.format(variant or 'Release')])
        if install_prefix is not None: args.extend(['-DCMAKE_INSTALL_PREFIX=' + install_prefix])
        try:
            self.cmake(args=args, cwd=self.build_dir, use_toolchain=True, window_height=self.window_height())
        except:
            self.show_logs()
            raise

    def build(self, target=None, variant=None, cwd=None):
        if target == 'install':
            display.phase("Installing")
        elif target:
            display.phase("Building target '{}'".format(target))
        else:
            display.phase("Building")
        args = ['--build', self.build_dir]
        if variant is not None: args.extend(['--config', variant])
        if target is not None: args.extend(['--target', target])
        if self.is_make_generator(): 
            args.extend(['--', '-j', str(multiprocessing.cpu_count())])
            if self.prefix.verbose: args.append('VERBOSE=1')
        self.cmake(args=args, cwd=cwd, window_height=self.window_height())

    def test(self, variant=None):
        display.phase("Testing")
        if 'check' in self.targets():
            self.build(target='check', variant=variant or 'Release')
        else:
            self.prefix.cmd.ctest((self.prefix.verbose and ['-VV'] or []) + ['-C', variant] +
                                  ['-j', str(multiprocessing.cpu_count())] + ['--output-on-failure'], cwd=self.build_dir, window_height=self.window_height())
