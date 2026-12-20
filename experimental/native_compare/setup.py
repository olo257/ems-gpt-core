from setuptools import Extension,setup
from Cython.Build import cythonize
setup(name="ems-dense-experiment",ext_modules=cythonize([Extension("array_kernel",["array_kernel.pyx"],extra_compile_args=["-O3","-ffp-contract=off","-fno-fast-math"])],compiler_directives={"language_level":3}))
