"""Offline release identity fixtures use synthetic archives and Git repositories."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
DEV8 = (
    'HEX-Windows-x64-dev8.zip',
    'HEX-macOS-apple-silicon-dev8.tar.gz',
    'HEX-macOS-intel-dev8.tar.gz',
)


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True).strip()


def commit(repo: Path, message: str) -> str:
    git(repo, 'add', '.')
    git(repo, '-c', 'user.name=Synthetic Test', '-c', 'user.email=synthetic@example.invalid',
        'commit', '-qm', message)
    return git(repo, 'rev-parse', 'HEAD')


def archive(path: Path, *, tar: bool = False) -> None:
    members = {'HEX/LICENSE': b'synthetic license', 'HEX/hexagent/GUIDE.md': b'synthetic guide'}
    if tar:
        with tarfile.open(path, 'w:gz') as package:
            for name, value in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(value)
                package.addfile(info, io.BytesIO(value))
    else:
        with zipfile.ZipFile(path, 'w') as package:
            for name, value in members.items():
                package.writestr(name, value)


@pytest.fixture
def release(tmp_path):
    source, download = tmp_path / 'source', tmp_path / 'download'
    for repo, remote in ((source, 'fixture/hex-source'), (download, 'fixture/hex-download')):
        repo.mkdir()
        git(repo, 'init', '-q')
        git(repo, 'remote', 'add', 'origin', f'https://github.com/{remote}.git')
    (source / 'hexagent').mkdir()
    (source / 'hexagent/__init__.py').write_text("__version__ = '1.0.0a9.dev17'\n", encoding='utf-8')
    (source / 'pyproject.toml').write_text('[project]\nversion = "1.0.0a9.dev17"\n', encoding='utf-8')
    runtime = commit(source, 'synthetic runtime')
    workflow = source / '.github/workflows/build.yml'
    workflow.parent.mkdir(parents=True)
    workflow.write_text(f'steps:\n  - uses: actions/checkout@synthetic\n    with:\n      ref: {runtime}\n', encoding='utf-8')
    build = commit(source, 'synthetic build workflow')
    retained = {}
    for name in DEV8:
        (download / name).write_bytes(('synthetic historical ' + name).encode())
        retained[name] = hashlib.sha256((download / name).read_bytes()).hexdigest()
    retained_snapshot = commit(download, 'synthetic historical assets')
    assets = []
    for name, platform in (('HEX-Windows-x64-dev17.zip', 'windows-x64'),
                           ('HEX-macOS-intel-dev17.tar.gz', 'macos-intel')):
        archive(download / name, tar=name.endswith('.tar.gz'))
        assets.append({'path': name, 'platform': platform, 'version': '1.0.0a9.dev17',
                       'runtime_source_sha': runtime, 'build_workflow_sha': build,
                       'workflow_path': '.github/workflows/build.yml',
                       'sha256': hashlib.sha256((download / name).read_bytes()).hexdigest(),
                       'required_members': ['HEX/LICENSE', 'HEX/hexagent/GUIDE.md']})
    snapshot = commit(download, 'synthetic archives')
    for asset in assets:
        asset['url'] = f'https://github.com/fixture/hex-download/raw/{snapshot}/{asset["path"]}'
    return source, download, {'schema': 'hex.release-identity.v1', 'synthetic': True,
                             'source_repository': 'fixture/hex-source',
                             'download_repository': 'fixture/hex-download',
                             'retained_from_sha': retained_snapshot,
                             'retained_assets': retained, 'assets': assets}


def validator():
    spec = importlib.util.spec_from_file_location('release_identity', ROOT / 'tools/release_identity.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify


def test_offline_zip_and_tar_identity(release):
    source, download, manifest = release
    result = validator()(manifest, source, download)
    assert result['ok'], result
    assert result['synthetic'] is True
    assert all(x['runtime_source_sha'] != x['build_workflow_sha'] for x in result['assets'])
    assert result['verification'] == 'local_git_objects_and_archive_bytes'


@pytest.mark.parametrize('field,value,expected', [
    ('version', '1.0.0a9.dev10', 'version'),
    ('sha256', '0' * 64, 'archive_hash'),
    ('runtime_source_sha', '0' * 40, 'runtime_source'),
    ('build_workflow_sha', '0' * 40, 'build_workflow'),
    ('url', 'https://github.com/fixture/hex-download/raw/main/HEX-Windows-x64-dev17.zip', 'immutable_url'),
    ('url', 'https://github.com/fixture/other/raw/' + 'a' * 40 + '/HEX-Windows-x64-dev17.zip', 'immutable_url'),
    ('required_members', ['HEX/missing-license'], 'archive_members'),
])
def test_identity_rejects_independent_mismatches(release, field, value, expected):
    source, download, manifest = release
    manifest['assets'][0][field] = value
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert expected in {error['check'] for error in result['errors']}


def test_immutable_url_is_bound_to_local_archive_bytes(release):
    source, download, manifest = release
    asset = manifest['assets'][0]
    (download / asset['path']).write_bytes(b'synthetic changed archive')
    asset['sha256'] = hashlib.sha256((download / asset['path']).read_bytes()).hexdigest()
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert 'url_bytes' in {error['check'] for error in result['errors']}


def test_deleted_or_edited_dev8_is_rejected(release):
    source, download, manifest = release
    (download / DEV8[0]).unlink()
    (download / DEV8[1]).write_bytes(b'synthetic changed old package')
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert len([x for x in result['errors'] if x['check'] == 'retained_asset']) == 2


def test_dev8_cannot_be_dropped_from_manifest(release):
    source, download, manifest = release
    manifest['retained_assets'].pop(DEV8[0])
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert 'retained_manifest' in {error['check'] for error in result['errors']}


def test_dev8_baseline_is_bound_to_historical_git_bytes(release):
    source, download, manifest = release
    (download / DEV8[0]).write_bytes(b'synthetic changed historical package')
    manifest['retained_assets'][DEV8[0]] = hashlib.sha256((download / DEV8[0]).read_bytes()).hexdigest()
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert 'retained_asset' in {error['check'] for error in result['errors']}


def test_workflow_must_checkout_declared_runtime(release):
    source, download, manifest = release
    workflow = source / '.github/workflows/build.yml'
    workflow.write_text('steps:\n  - uses: actions/checkout@synthetic\n    with:\n      ref: main\n', encoding='utf-8')
    build = commit(source, 'synthetic mutable source ref')
    manifest['assets'][0]['build_workflow_sha'] = build
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert 'workflow_source_ref' in {error['check'] for error in result['errors']}


def test_metadata_version_split_is_rejected(release):
    source, download, manifest = release
    (source / 'pyproject.toml').write_text('[project]\nversion = "1.0.0a9.dev10"\n', encoding='utf-8')
    runtime = commit(source, 'synthetic metadata drift')
    manifest['assets'][0]['runtime_source_sha'] = runtime
    result = validator()(manifest, source, download)
    assert not result['ok']
    assert 'version' in {error['check'] for error in result['errors']}


def test_offline_cli_writes_reviewable_report(release, tmp_path):
    source, download, manifest = release
    input_path, report_path = tmp_path / 'manifest.json', tmp_path / 'report.json'
    input_path.write_text(json.dumps(manifest), encoding='utf-8')
    run = subprocess.run([sys.executable, str(ROOT / 'tools/release_identity.py'),
                          '--manifest', str(input_path), '--source-repo', str(source),
                          '--download-repo', str(download), '--report', str(report_path)],
                         capture_output=True, text=True, encoding='utf-8')
    assert run.returncode == 0, run.stderr + run.stdout
    assert json.loads(report_path.read_text(encoding='utf-8'))['ok']
