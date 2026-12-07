"""Build once on develop; promote verified immutable images through environments."""
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace
from service_version import SERVICES, ROOT, parse_version, read_version

BASELINE = 'dd39e2a'
PREFIX = re.compile(r'^(feat|fix|chore|doc)(?:\([a-z0-9.-]+\))?: .+')
ORDER = ['develop', 'stage', 'Preproduction', 'Production']


def run(*args):
    return subprocess.check_output(args, text=True, encoding='utf-8').strip()


def git(*args):
    return run('git', *args)


def next_version(previous, messages):
    counts = Counter()
    for message in messages:
        match = PREFIX.fullmatch(message)
        if not match:
            raise ValueError('Commit must use feat, fix, chore or doc: ' + message)
        counts[match[1]] += 1
    major, minor, patch = parse_version(previous)[0]
    if counts['feat']:
        minor += counts['feat']
        patch = 0
    patch += counts['fix'] + counts['chore'] + counts['doc']
    version = f'{major}.{minor}.{patch}'
    parse_version(version)
    return version, dict(counts)


def plan(service):
    prefix = service + '/v'
    tags = git('tag', '--merged', 'HEAD', '--list', prefix + '*').splitlines()
    latest = max(tags, key=lambda tag: parse_version(tag[len(prefix):])[0]) if tags else None
    previous = latest[len(prefix):] if latest else read_version(ROOT / SERVICES[service]['path'])
    base = latest or BASELINE
    # Count actual commits once; merge commit subjects are not changes.
    messages = git('log', '--no-merges', '--format=%s', base + '..HEAD', '--',
                   SERVICES[service]['path'], 'observability', 'scripts', 'ci', '.github', 'compose.yaml', '*.md').splitlines()
    version, counts = next_version(previous, messages)
    return version, counts, latest


def annotation(tag):
    return json.loads(git('for-each-ref', '--format=%(contents)', 'refs/tags/' + tag))


def tag_record(tag, record):
    if git('tag', '--list', tag):
        if annotation(tag) != record:
            raise ValueError('Refusing to replace immutable tag ' + tag)
        return
    git('tag', '-a', tag, record['revision'], '-m', json.dumps(record, sort_keys=True))
    git('push', 'origin', 'refs/tags/' + tag)


def promotion_record(service, environment, tag, image_repo):
    if not tag.startswith(service + '/v'):
        raise ValueError('Select a release tag belonging to this service')
    parse_version(tag[len(service) + 2:])
    record = annotation(tag)
    if record['service'] != service or tag != service + '/v' + record['version']:
        raise ValueError('Release identity does not match the selected tag')
    if not re.fullmatch(r'[a-f0-9]{40}', record['revision']):
        raise ValueError('Invalid release source revision')
    predecessor = ORDER[ORDER.index(environment) - 1]
    if predecessor != 'develop' and annotation(service + '/' + predecessor + '/v' + record['version']) != record:
        raise ValueError('Previous environment has not approved this exact image')
    if not re.fullmatch(re.escape(image_repo) + r'@sha256:[a-f0-9]{64}', record['image']):
        raise ValueError('Invalid release image digest')
    if git('rev-parse', tag + '^{commit}') != record['revision']:
        raise ValueError('Release revision mismatch')
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--service', required=True, choices=SERVICES)
    parser.add_argument('--environment', required=True, choices=['local'] + ORDER)
    parser.add_argument('--release-tag', default='')
    options = parser.parse_args()
    service, environment = options.service, options.environment
    revision = git('rev-parse', 'HEAD')
    repository = os.environ['GITHUB_REPOSITORY'].lower()
    image_repo = f'ghcr.io/{repository}/{service}'
    spec = importlib.util.spec_from_file_location('ci_service', ROOT / 'scripts/ci-service.py')
    ci = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ci)
    ci.settings(SimpleNamespace(service=service, environment=environment))
    if environment != 'local':
        expected_branch = 'develop' if environment == 'develop' else 'main'
        if os.environ.get('GITHUB_REF') != 'refs/heads/' + expected_branch:
            raise ValueError('Publication requires branch ' + expected_branch)
        git('config', 'user.name', 'github-actions[bot]')
        git('config', 'user.email', '41898282+github-actions[bot]@users.noreply.github.com')
    if environment in ORDER[1:]:
        tag = options.release_tag
        record = promotion_record(service, environment, tag, image_repo)
        run('docker', 'pull', record['image'])
        ci.smoke(SimpleNamespace(service=service, environment=environment, image=record['image'],
                                 version=record['version'], revision=record['revision']))
        tag_record(service + '/' + environment + '/v' + record['version'], record)
    else:
        if environment == 'local':
            version = read_version(ROOT / SERVICES[service]['path'])
            counts = {}
        else:
            version, counts, latest = plan(service)
            if not counts:
                print('No unreleased changes for this service; existing release:', latest)
                return
        tag = service + '/v' + version
        build_id = os.environ.get('GITHUB_RUN_ID', '0') + '-' + os.environ.get('GITHUB_RUN_ATTEMPT', '0')
        image = image_repo + ':v' + version + '-' + build_id if environment == 'develop' else 'paymentagent-ci/' + service + ':local'
        run('docker', 'build', '--build-arg', 'SOURCE_REVISION=' + revision,
            '--build-arg', 'SERVICE_VERSION=' + version,
            '--label', 'org.opencontainers.image.version=' + version,
            '--label', 'org.opencontainers.image.revision=' + revision,
            '--label', 'org.opencontainers.image.source=https://github.com/' + repository,
            '-t', image, SERVICES[service]['path'])
        ci.smoke(SimpleNamespace(service=service, environment=environment, image=image, version=version, revision=revision))
        record = dict(service=service, version=version, revision=revision, counts=counts, image=image, deployed=False)
        if environment == 'develop':
            # Each attempt has a unique upload tag; the Git release pins its digest forever.
            run('docker', 'push', image)
            inspection = json.loads(run('docker', 'image', 'inspect', image))[0]
            record['image'] = next(d for d in inspection['RepoDigests'] if d.startswith(image_repo + '@sha256:'))
            tag_record(tag, record)
    target = ROOT / 'artifacts/ci' / service / environment / 'image.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(dict(record, environment=environment), indent=2) + '\n')
    print(target.read_text())


if __name__ == '__main__':
    main()
