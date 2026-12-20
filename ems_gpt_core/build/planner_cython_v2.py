"""Build the reviewed dense V2 kernel and matching Python ABI adapter.
No generated code is committed; both artifacts go into the runtime image.
"""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
from setuptools import Extension,setup
from Cython.Build import cythonize

CORE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(CORE))
from planner_backend_fingerprint import DENSE_BACKEND_ABI, source_fingerprint
from planner_dense_driver_v2 import generate

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    inputs=Path(__file__).resolve().parent
    build=inputs/".build-v2"
    build.mkdir(exist_ok=True)
    generated_driver=generate()
    source=source_fingerprint(CORE)
    template=(inputs/"planner_dense_kernel_v2.pyx").read_text()
    header=(inputs/"planner_dense_params_v2.h").read_bytes()
    h=sha256()
    for payload in (source.encode(),generated_driver.encode(),template.encode(),header,str(DENSE_BACKEND_ABI).encode()):
        h.update(len(payload).to_bytes(8,"big"));h.update(payload)
    build_id=h.hexdigest()
    metadata=f"BACKEND_ABI = {DENSE_BACKEND_ABI!r}\nSOURCE_SHA256 = {source!r}\nBUILD_ID = {build_id!r}\n"
    pyx=build/"planner_dense_kernel_v2.pyx"
    pyx.write_text(template+"\n"+metadata)
    extension=Extension("planner_dense_kernel_v2",[str(pyx)],include_dirs=[str(inputs)],
        extra_compile_args=["-O3","-ffp-contract=off","-fno-fast-math"])
    setup(name="ems-gpt-dense-v2",ext_modules=cythonize([extension],
        compiler_directives={"language_level":3,"binding":True}),script_args=[
        "build_ext","--build-lib",str(output),"--build-temp",str(build/"temp")])
    # Write wrapper only after native build succeeds. Match both compiled and
    # generated halves, then let the startup selector verify current sources.
    wrapper=generated_driver+metadata+"""
from planner_dense_kernel_v2 import advance, BACKEND_ABI as _native_abi, SOURCE_SHA256 as _native_source, BUILD_ID as _native_build
if (_native_abi, _native_source, _native_build)!=(BACKEND_ABI, SOURCE_SHA256, BUILD_ID):
    raise ImportError("Mismatched Cython V2 kernel and driver")
optimize_energy_horizon=make_solver(advance)
"""
    (output/"planner_dispatch_cython_v2.py").write_text(wrapper)

if __name__=="__main__":
    main()
