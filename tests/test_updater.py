"""Updater: version rules, digest check, swap and rollback. No network, no Fusion."""
import hashlib, importlib.util, io, os, sys, tempfile, zipfile
here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('updater', os.path.join(here, '..', 'IgorSurface', 'lib', 'updater.py'))
u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)

def rel(tag, **k):
    return dict({'tag_name': tag, 'assets': [{'name': u.ASSET, 'digest': 'sha256:ab',
                 'browser_download_url': 'https://github.com/%s/releases/download/%s/x.zip' % (u.REPO, tag)}]}, **k)
assert u.newer(rel('v1.10.0'), '1.9.9')[0] == 'v1.10.0'
assert not u.newer(rel('v1.3.1'), '1.3.1') and not u.newer(rel('v1.3.0'), '1.3.1')
assert not u.newer(rel('v2.0.0', prerelease=True), '1.0.0') and not u.newer(rel('beta'), '1.0.0')
bad = rel('v2.0.0'); bad['assets'][0]['browser_download_url'] = 'https://example.com/x.zip'
assert not u.newer(bad, '1.0.0')
assert u.version(u.installed()), 'manifest version must be X.Y.Z'

def package(*names):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for n in names:
            z.writestr('%s/%s.manifest' % (n, n), 'new')
        z.writestr('../fora.txt', 'x'); z.writestr('IgorSurface/../../fora.txt', 'x')
    return b.getvalue()
sha = lambda d: hashlib.sha256(d).hexdigest()
with tempfile.TemporaryDirectory() as t:
    addins = os.path.join(t, 'API', 'AddIns'); os.makedirs(os.path.join(addins, 'IgorSurface'))
    f = os.path.join(addins, 'IgorSurface', 'IgorSurface.manifest')
    open(f, 'w').write('old')
    read = lambda: open(f).read()
    good = package(*u.ADDINS)
    for data, digest in ((good, 'f' * 64), (package('IgorSurface'), sha(package('IgorSurface')))):
        try:
            u.install(data, digest, addins); raise SystemExit('should refuse')
        except ValueError:
            assert read() == 'old' and os.listdir(os.path.join(t, 'API')) == ['AddIns']
    real, calls = os.rename, []
    def flaky(a, b):
        calls.append(a)
        if len(calls) == 3: raise OSError('locked')
        real(a, b)
    os.rename = flaky
    try:
        u.install(good, sha(good), addins); raise SystemExit('should fail')
    except OSError:
        assert read() == 'old'
    finally:
        os.rename = real
    u.install(good, sha(good), addins)
    assert read() == 'new' and sorted(os.listdir(addins)) == sorted(u.ADDINS)
    assert os.listdir(os.path.join(t, 'API')) == ['AddIns'] and not os.path.exists(os.path.join(t, 'fora.txt'))
print('updater ok')
