import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import release


class VersionTests(unittest.TestCase):
    def test_promotion_requires_same_digest_and_predecessor(self):
        repo = 'ghcr.io/owner/repo/public-api'
        record = dict(service='public-api', version='1.2.3', revision='a' * 40,
                      image=repo + '@sha256:' + 'b' * 64)
        with patch.object(release, 'annotation', return_value=record) as lookup, patch.object(release, 'git', return_value='a' * 40):
            self.assertEqual(release.promotion_record('public-api', 'Production', 'public-api/v1.2.3', repo), record)
            self.assertEqual(lookup.call_args.args, ('public-api/Preproduction/v1.2.3',))
        with patch.object(release, 'annotation', side_effect=[record, dict(record, image=repo + '@sha256:' + 'c' * 64)]):
            with self.assertRaises(ValueError):
                release.promotion_record('public-api', 'Production', 'public-api/v1.2.3', repo)
        with patch.object(release, 'annotation', return_value=dict(record, image=repo + ':latest')):
            with self.assertRaises(ValueError):
                release.promotion_record('public-api', 'stage', 'public-api/v1.2.3', repo)
        with self.assertRaises(ValueError):
            release.promotion_record('public-api', 'stage', 'common/v1.2.3', repo)

    def test_counts(self):
        version, counts = release.next_version('1.4.7', ['feat: a', 'feat(api): b', 'fix: c', 'doc: d', 'chore: e'])
        self.assertEqual(version, '1.6.3')
        self.assertEqual(counts, dict(feat=2, fix=1, doc=1, chore=1))
        self.assertEqual(release.next_version('1.4.7', ['fix: a', 'fix: b'])[0], '1.4.9')
        self.assertEqual(release.next_version('1.4.7', [])[0], '1.4.7')

    def test_invalid_prefix(self):
        for subject in ['add feature', 'docs: typo', 'feat!: break', 'feat: ']:
            with self.assertRaises(ValueError):
                release.next_version('0.1.0', [subject])

    def test_git_history_and_immutable_tag(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                release.git('init', '-q')
                release.git('config', 'user.name', 'Test')
                release.git('config', 'user.email', 'test@example.com')
                Path('svc').mkdir()
                Path('svc/Version.props').write_text('<Project><PropertyGroup><Version>0.1.0</Version></PropertyGroup></Project>')
                release.git('add', '.')
                release.git('commit', '-qm', 'legacy baseline')
                baseline = release.git('rev-parse', 'HEAD')
                with patch.object(release, 'ROOT', Path(directory)), patch.object(release, 'BASELINE', baseline), patch.dict(release.SERVICES, {'test': {'path': 'svc'}}):
                    Path('svc/code').write_text('first')
                    release.git('add', '.')
                    release.git('commit', '-qm', 'feat: first')
                    self.assertEqual(release.plan('test')[:2], ('0.2.0', {'feat': 1}))
                    record = dict(revision=release.git('rev-parse', 'HEAD'), version='0.2.0')
                    release.git('tag', '-a', 'test/v0.2.0', '-m', release.json.dumps(record))
                    self.assertEqual(release.plan('test')[:2], ('0.2.0', {}))
                    release.tag_record('test/v0.2.0', record)
                    with self.assertRaises(ValueError):
                        release.tag_record('test/v0.2.0', dict(record, version='0.3.0'))
                    Path('svc/code').write_text('fixed')
                    release.git('add', '.')
                    release.git('commit', '-qm', 'fix: correction')
                    self.assertEqual(release.plan('test')[:2], ('0.2.1', {'fix': 1}))
            finally:
                os.chdir(original)


if __name__ == '__main__':
    unittest.main()
