"""Build only selected implementations from their database-pinned Git trees."""
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

import yaml

from generator.common import decode, digest, inside, pinned, require
from generator.native import layouts

SAMPLES = 512

# The database pin predates both wide=True and the map profile that uses it.
# Only the stability runner reads these files, after the binary has been built.
REFERENCE_FIXES = {
    ("66a4ae8f4f54b6f536fa1ff8fd333f875799a5a4", "kernels/polynomial-interpolation-n4/direct"): {
        "revision": "ba919bb951034c0880ad7d131c44822408cbb354",
        "files": ["stability/definition.py", "stability/maps/polynomial_interpolation_n4.py"],
    }
}


def prepare_reference(repo, source, revision, directory):
    fix = REFERENCE_FIXES.get((revision, directory))
    if fix is None:
        return None
    ref = fix["revision"]
    subprocess.run(["git", "merge-base", "--is-ancestor", ref, "HEAD"], cwd=repo, check=True)
    for path in fix["files"]:
        data = subprocess.check_output(["git", "show", f"{ref}:{path}"], cwd=repo)
        inside(source, path).write_bytes(data)
    return fix


def checkout(repo, revision, directory, mid, dest):
    require(pinned(revision) and re.fullmatch(r"kernels/[a-z0-9-]+/[a-z0-9-]+", directory)
            and re.fullmatch("M[0-9]{6,}", mid), "Invalid source selection")
    # Only trusted commits reachable from the reviewed registry may run.
    subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"], cwd=repo, check=True)
    family = directory.split("/")[1]
    common = ["CMakeLists.txt", "include", "python", "tools", "src", "schemas"]
    for base in ("kernels/" + family, "stability"):
        paths = subprocess.check_output(["git", "ls-tree", revision + ":" + base], cwd=repo, text=True)
        common.extend(base + "/" + line.split("\t", 1)[1] for line in paths.splitlines()
                      if " blob " in line.split("\t", 1)[0])
    common.append("stability/maps/" + family.replace("-", "_") + ".py")
    # Reference records can have a suffix after the map ID.
    refs = subprocess.check_output(["git", "ls-tree", "--name-only", revision + ":references"],
                                   cwd=repo, text=True)
    common.extend("references/" + p for p in refs.splitlines() if p.startswith(mid))
    tar = dest.parent / "source.tar"
    subprocess.run(["git", "archive", "-o", str(tar), revision, "--", *common, directory],
                   cwd=repo, check=True)
    with tarfile.open(tar) as archive:
        require(all(e.isfile() or e.isdir() for e in archive), "Unexpected archive entry")
        archive.extractall(dest, filter="data")


def library(repo, directory, manifest, revision, jobs=2):
    family, slug = directory.split("/")[1:]
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        source, build, stage = work / "source", work / "build", work / "site"
        checkout(repo, revision, directory, manifest["map"], source)
        pinned_manifest = yaml.safe_load(inside(source, directory + "/implementation.yml").read_bytes())
        require(manifest == pinned_manifest, "Registry does not match the pinned build manifest")
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL") if k in os.environ}
        env.update(HOME=tmp, GITHUB_SHA=revision, PYTHONPATH=str(stage), PYTHONDONTWRITEBYTECODE="1",
                   OPENBLAS_NUM_THREADS="1", OT_RUNNER="production")

        def run(*command):
            subprocess.run(command, cwd=source, env=env, check=True, timeout=1200)

        selection = work / "ids.txt"
        selection.write_text(manifest["id"] + "\n")
        run("cmake", "-S", source, "-B", build, "-DCMAKE_BUILD_TYPE=Release",
            "-DSKBUILD=ON", "-DBUILD_TESTING=OFF", "-DOT_IMPLEMENTATION_SELECTION=" + str(selection),
            "-DPython_EXECUTABLE=" + sys.executable)
        run("cmake", "--build", build, "--parallel", str(jobs))
        shutil.copytree(source / "python/opentanuki_kernels", stage / "opentanuki_kernels")
        run("cmake", "--install", build, "--prefix", stage)
        lib = stage / "opentanuki_kernels/otkernels.so"
        raw = lib.read_bytes()
        require(0 < len(raw) <= 64 << 20, "Bad library size")
        reference = prepare_reference(repo, source, revision, directory)
        run(sys.executable, "-m", "stability", "--map", family, "--samples", str(SAMPLES),
            "--seed", "44", "--output", work / "results.json")
        report = decode((work / "results.json").read_bytes())
        require(lib.read_bytes() == raw and report["commit"] == revision and report["map"] == family
                and report["scalar_agreement"] is True and report["samples"] == SAMPLES
                and report["seed"] == 44 and set(report["implementations"]) == {slug}, "Unverified build")
        if reference is not None:
            report["reference_override"] = reference
        symbols = subprocess.check_output(["nm", "-D", "--defined-only", lib], text=True)
        names = {line.split()[-1] for line in symbols.splitlines() if line.strip()}
        require({"ot_abi_version", "ot_implementation_at", "ot_implementation_count",
                 "ot_implementation_available"} <= names, "Incomplete native registry")
        exports = []
        method = report["implementations"][slug]
        require(method["id"] == manifest["id"] and "scalar" in method["backends"], "Missing scalar fallback")
        for backend in method["backends"]:
            if backend == "auto":
                continue
            v = manifest["variants"][backend]
            require(v["kernel"] == method["kernels"][backend]
                    and v["fused_multiply_add"] == method["fused_multiply_add"][backend],
                    "Native backend mismatch")
            for kind, symbol in manifest["symbols"].items():
                require(kind in method["precisions"], "Missing native precision")
                for layout in layouts(manifest):
                    fn = symbol + ("_planar" if layout == "planar" else "")
                    require(fn in names, f"Missing symbol {fn}")
                    exports.append(dict(map=manifest["map"], algorithm=manifest["algorithm"],
                                        implementation=manifest["id"], circuit=manifest["circuit"],
                                        kernel=v["kernel"], dtype=kind, layout=layout,
                                        requires=v["requires"], symbol=fn))
        sha = digest(raw)
        versions = re.findall(r"GLIBC_([0-9.]+)", subprocess.check_output(
            ["readelf", "--version-info", lib], text=True))
        descriptor = dict(sha256=sha, size_bytes=len(raw), format="so",
                          os="linux", architecture=platform.machine(), abi_version=manifest["abi_version"],
                          source_revision=revision, exports=exports, libc="glibc")
        if versions:
            descriptor["minimum_libc"] = max(versions, key=lambda v: tuple(map(int, v.split("."))))
        return raw, descriptor, report
