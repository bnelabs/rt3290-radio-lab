#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build pinned driver sources in ignored directories. Never install or load."""
import argparse
import datetime
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

TRACK = Path(__file__).resolve().parent


def call(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='loimu', choices=['loimu', 'joquers', 'florescu-theodor-n4h', 'umbertozappi'])
    parser.add_argument('--fetch', action='store_true', help='Allow cloning/fetching pinned sources; otherwise offline.')
    parser.add_argument('--compat', action='store_true', help='Apply the recorded target-header compatibility patch.')
    parser.add_argument('--headers', type=Path, default=Path('/lib/modules/6.8.0-149-generic/build'))
    parser.add_argument('--output', type=Path, help='JSON result path; default inside the new build directory.')
    args = parser.parse_args()
    source = next(s for s in json.loads((TRACK / 'sources.json').read_text())['driver_sources'] if s['id'] == args.source)
    cache = TRACK / '.cache'
    cache.mkdir(exist_ok=True)
    checkout = cache / args.source
    if args.fetch:
        if not checkout.exists():
            call(['git', 'clone', '--no-checkout', source['repository'] + '.git', str(checkout)])
        else:
            remote = call(['git', '-C', str(checkout), 'remote', 'get-url', 'origin'], text=True).stdout.strip()
            if remote.removesuffix('.git') != source['repository']:
                raise SystemExit('Unexpected source remote; refusing fetch')
        call(['git', '-C', str(checkout), 'fetch', 'origin', source['revision']])
    if not checkout.is_dir():
        raise SystemExit('Pinned checkout unavailable; use --fetch once or provide the cached repository')
    archive = call(['git', '-C', str(checkout), 'archive', source['revision']]).stdout
    build = Path(tempfile.mkdtemp(prefix=args.source + '-', dir=cache))
    with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
        tree.extractall(build, filter='data')
    # Verify the exact pinned bytes before compiling, including the unused helper.
    for name, expected in source['files_sha256'].items():
        if hashlib.sha256((build / name).read_bytes()).hexdigest() != expected:
            raise SystemExit('Source hash mismatch: ' + name)
    patch = TRACK / 'compat-6.8.0-149.patch'
    if args.compat:
        # Isolate git apply from the enclosing radio-lab repository's prefix.
        call(['git', 'init', '--quiet'], cwd=build)
        call(['git', 'apply', '--check', str(patch)], cwd=build)
        call(['git', 'apply', str(patch)], cwd=build)
    command = ['make', '-C', str(args.headers.resolve()), 'M=' + str(build), '-j2', 'modules']
    started = datetime.datetime.now().astimezone().isoformat()
    # Direct kbuild target; do not invoke upstream install scripts or DKMS.
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=240)
        code, log = result.returncode, result.stdout
    except subprocess.TimeoutExpired as error:
        code, log = 124, (error.stdout or b'') + b'\nBUILD TIMEOUT\n'
    (build / 'build.log').write_bytes(log)
    report = dict(started_at=started, evidence_class='offline-build', source=source['repository'],
                  revision=source['revision'], compat=args.compat,
                  patch_sha256=hashlib.sha256(patch.read_bytes()).hexdigest() if args.compat else None,
                  command=command, exit_code=code, build_directory=str(build),
                  log_sha256=hashlib.sha256(log).hexdigest(), installed=False, loaded=False,
                  compiler=call(['gcc', '--version'], text=True).stdout.splitlines()[0])
    module = build / 'rtbth.ko'
    if code == 0 and module.is_file():
        report.update(module_sha256=hashlib.sha256(module.read_bytes()).hexdigest(),
                      module_size=module.stat().st_size,
                      modinfo=call(['modinfo', str(module)], text=True).stdout)
    output = args.output or build / 'build.json'
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(result=str(output), build_directory=str(build), exit_code=code)))
    raise SystemExit(code)


if __name__ == '__main__':
    main()
