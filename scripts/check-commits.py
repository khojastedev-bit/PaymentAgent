import os
import re
from release import git, next_version

base, head = os.environ['BASE_SHA'], os.environ['HEAD_SHA']
if not all(re.fullmatch(r'[a-f0-9]{40}', value) for value in (base, head)):
    raise ValueError('Full base and head commit hashes are required')
messages = git('log', '--no-merges', '--format=%s', base + '..' + head).splitlines()
next_version('0.0.0', messages)
next_version('0.0.0', [os.environ['PR_TITLE']])
print('PASS commit subjects and squash title')
