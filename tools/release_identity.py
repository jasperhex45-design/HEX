"""Verify release identity against local Git objects and archive bytes, offline.

The manifest declares build provenance. This check verifies those declarations
against the supplied repositories. It does not attest a compiled binary's origin.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
from urllib.parse import unquote, urlparse
import zipfile


DEV8 = (
    'HEX-Windows-x64-dev8.zip',
    'HEX-macOS-apple-silicon-dev8.tar.gz',
    'HEX-macOS-intel-dev8.tar.gz',
)
SHA = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')


def git_bytes(repo: Path, *arguments: str) -> bytes:
    process = subprocess.run(['git', '-C', str(repo), *arguments], capture_output=True)
    if process.returncode:
        raise ValueError(process.stderr.decode('utf-8', errors='replace').strip())
    return process.stdout


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def local_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative:
        raise ValueError('expected a repository-relative POSIX path')
    parts = PurePosixPath(relative)
    if parts.is_absolute() or '..' in parts.parts:
        raise ValueError('path escapes the repository')
    path = (root / relative).resolve()
    path.relative_to(root.resolve())
    return path


def immutable_target(url: str, repository: str) -> tuple[str, str]:
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.query or parsed.fragment or parsed.username:
        raise ValueError('expected an HTTPS URL without query or fragment')
    parts = unquote(parsed.path).strip('/').split('/')
    if parsed.netloc == 'github.com' and len(parts) >= 5 and parts[2] == 'raw':
        owner_repo, revision, path = '/'.join(parts[:2]), parts[3], '/'.join(parts[4:])
    elif parsed.netloc == 'raw.githubusercontent.com' and len(parts) >= 4:
        owner_repo, revision, path = '/'.join(parts[:2]), parts[2], '/'.join(parts[3:])
    else:
        raise ValueError('expected a GitHub raw URL pinned to a full commit SHA')
    if owner_repo != repository or not SHA.fullmatch(revision):
        raise ValueError('repository mismatch or mutable/incomplete revision')
    return revision, path


def verify(manifest: dict, source_repo: Path, download_repo: Path) -> dict:
    errors, assets = [], []

    def fail(check: str, detail: str, asset: str = '') -> None:
        errors.append({'check': check, 'asset': asset, 'detail': detail})

    if manifest.get('schema') != 'hex.release-identity.v1':
        fail('schema', 'expected hex.release-identity.v1')
    for repo, key in ((source_repo, 'source_repository'), (download_repo, 'download_repository')):
        try:
            remote = git_bytes(repo, 'remote', 'get-url', 'origin').decode().strip()
            expected = manifest[key]
            if remote.removesuffix('.git') not in (f'https://github.com/{expected}', f'git@github.com:{expected}'):
                raise ValueError('origin does not match the manifest repository')
        except (KeyError, ValueError, OSError) as error:
            fail('repository', str(error), key)
    retained = manifest.get('retained_assets')
    retained_from = manifest.get('retained_from_sha', '')
    if not isinstance(retained_from, str) or not SHA.fullmatch(retained_from):
        fail('retained_manifest', 'retained_from_sha must identify the historical download snapshot')
        retained_from = ''
    if not isinstance(retained, dict) or not set(DEV8).issubset(retained):
        fail('retained_manifest', 'all three historical dev8 assets need baseline SHA256 values')
        retained = retained if isinstance(retained, dict) else {}
    for name, expected in retained.items():
        try:
            if not isinstance(expected, str) or not SHA256.fullmatch(expected):
                raise ValueError('expected a baseline SHA256')
            historical = git_bytes(download_repo, 'show', f'{retained_from}:{name}')
            if hashlib.sha256(historical).hexdigest() != expected:
                raise ValueError('baseline hash differs from historical Git bytes')
            if file_hash(local_path(download_repo, name)) != expected:
                raise ValueError('historical bytes differ from the baseline')
        except (ValueError, OSError) as error:
            fail('retained_asset', str(error), name)
    declared_assets = manifest.get('assets')
    if not isinstance(declared_assets, list) or not declared_assets:
        fail('assets', 'expected at least one current asset')
        declared_assets = []
    for asset in declared_assets:
        if not isinstance(asset, dict):
            fail('asset', 'expected an object')
            continue
        name = asset.get('path', '')
        if not isinstance(name, str):
            fail('asset', 'path must be a string')
            continue
        observed = {key: asset.get(key) for key in ('path', 'platform', 'version', 'runtime_source_sha', 'build_workflow_sha', 'url')}
        assets.append(observed)
        runtime = asset.get('runtime_source_sha', '')
        build = asset.get('build_workflow_sha', '')
        runtime = runtime if isinstance(runtime, str) else ''
        build = build if isinstance(build, str) else ''
        if not asset.get('platform'):
            fail('platform', 'platform is required', name)
        for revision, check in ((runtime, 'runtime_source'), (build, 'build_workflow')):
            try:
                if not isinstance(revision, str) or not SHA.fullmatch(revision):
                    raise ValueError('expected a full commit SHA')
                git_bytes(source_repo, 'cat-file', '-e', f'{revision}^{{commit}}')
            except (ValueError, OSError) as error:
                fail(check, str(error), name)
        try:
            init = git_bytes(source_repo, 'show', f'{runtime}:hexagent/__init__.py').decode('utf-8')
            project = git_bytes(source_repo, 'show', f'{runtime}:pyproject.toml').decode('utf-8')
            package_version = re.search(r'''(?m)^__version__\s*=\s*['"]([^'"]+)['"]''', init)
            project_version = re.search(r'''(?ms)^\[project\]\s*\n(?:(?!^\[).)*?^version\s*=\s*['"]([^'"]+)['"]''', project)
            versions = [match.group(1) if match else None for match in (package_version, project_version)]
            observed['source_versions'] = versions
            if not asset.get('version') or versions != [asset['version'], asset['version']]:
                fail('version', f'declared {asset.get("version")!r}, source metadata {versions!r}', name)
        except (ValueError, OSError, UnicodeError) as error:
            fail('version', str(error), name)
        try:
            workflow_path = asset['workflow_path']
            local_path(source_repo, workflow_path)
            workflow = git_bytes(source_repo, 'show', f'{build}:{workflow_path}').decode('utf-8')
            if not re.search(r'(?m)^\s*ref:\s*[\'"]?' + re.escape(runtime) + r'[\'"]?\s*(?:#.*)?$', workflow):
                fail('workflow_source_ref', 'build workflow does not pin the declared runtime source', name)
        except (KeyError, ValueError, OSError, UnicodeError) as error:
            fail('build_workflow', str(error), name)
        archive = None
        try:
            archive = local_path(download_repo, name)
            actual = file_hash(archive)
            observed['archive_sha256'] = actual
            if actual != asset.get('sha256'):
                fail('archive_hash', f'declared {asset.get("sha256")!r}, observed {actual}', name)
        except (ValueError, OSError) as error:
            fail('archive_hash', str(error), name)
        try:
            revision, url_path = immutable_target(asset['url'], manifest['download_repository'])
            if url_path != name:
                raise ValueError('URL path differs from archive path')
            git_bytes(download_repo, 'cat-file', '-e', f'{revision}^{{commit}}')
            blob = git_bytes(download_repo, 'show', f'{revision}:{url_path}')
            url_hash = hashlib.sha256(blob).hexdigest()
            observed['url_commit'], observed['url_blob_sha256'] = revision, url_hash
            if url_hash != observed.get('archive_sha256') or url_hash != asset.get('sha256'):
                fail('url_bytes', 'fixed URL Git blob differs from the local archive or declared hash', name)
        except (KeyError, ValueError, OSError, TypeError) as error:
            fail('immutable_url', str(error), name)
        try:
            required = asset['required_members']
            if not isinstance(required, list) or not required or not all(isinstance(item, str) and item for item in required):
                raise ValueError('required_members must list license and runtime data paths')
            if not any(PurePosixPath(item).name == 'LICENSE' for item in required) or not any(item.endswith('/hexagent/GUIDE.md') for item in required):
                raise ValueError('required_members must include LICENSE and hexagent/GUIDE.md')
            if archive is None:
                raise ValueError('archive unavailable')
            if name.endswith('.zip'):
                with zipfile.ZipFile(archive) as package:
                    members = set(package.namelist())
            elif name.endswith('.tar.gz'):
                with tarfile.open(archive, 'r:gz') as package:
                    members = set(package.getnames())
            else:
                raise ValueError('supported formats are .zip and .tar.gz')
            if missing := set(required) - members:
                fail('archive_members', f'missing required members {sorted(missing)}', name)
        except (KeyError, ValueError, OSError, zipfile.BadZipFile, tarfile.TarError) as error:
            fail('archive_members', str(error), name)
    return {'schema': 'hex.release-identity-report.v1', 'ok': not errors,
            'synthetic': manifest.get('synthetic') is True,
            'retained_from_sha': retained_from,
            'verification': 'local_git_objects_and_archive_bytes',
            'compiled_runtime_provenance': 'declared_not_independently_attested',
            'installation': 'unverified', 'real_host': 'unverified', 'media_quality': 'unverified',
            'assets': assets, 'errors': errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--source-repo', type=Path, required=True)
    parser.add_argument('--download-repo', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding='utf-8-sig'))
        if not isinstance(manifest, dict):
            raise ValueError('manifest must be an object')
        result = verify(manifest, args.source_repo.resolve(), args.download_repo.resolve())
    except (OSError, ValueError) as error:
        result = {'schema': 'hex.release-identity-report.v1', 'ok': False,
                  'errors': [{'check': 'input', 'detail': str(error)}]}
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(serialized, encoding='utf-8')
    print(serialized, end='')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
