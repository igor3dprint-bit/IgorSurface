"""Once a day, asks GitHub for a newer release and, if the user agrees, replaces the add-ins.
Only the public release API is contacted; nothing about the user or the design is sent."""
import hashlib, io, json, os, re, shutil, tempfile, threading, time, urllib.request, zipfile

REPO = 'igor3dprint-bit/IgorSurface'
ASSET = 'IgorPlugins-Fusion.zip'
ADDINS = ('IgorSurface', 'IgorPattern')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # ...\AddIns\IgorSurface
STAMP = os.path.join(os.environ.get('APPDATA', os.path.expanduser('~')), 'IgorSurface', 'atualizacao.txt')
EVENT = 'IgorSurfaceUpdate'
_keep = []


def version(text):
    m = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', text or '')
    return tuple(map(int, m.groups())) if m else None


def installed():
    with open(os.path.join(ROOT, 'IgorSurface.manifest'), encoding='utf-8-sig') as f:
        return json.load(f)['version']


def get(url, limit=50_000_000):
    req = urllib.request.Request(url, headers={'User-Agent': 'IgorSurface'})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError('arquivo grande demais')
    return data


def newer(release, current):
    """(tag, url, sha256) when the release is newer and carries a digest, else None."""
    new, old = version(release.get('tag_name')), version(current)
    if not new or not old or new <= old or release.get('draft') or release.get('prerelease'):
        return None
    prefix = 'https://github.com/%s/releases/download/' % REPO
    for a in release.get('assets', []):
        digest = a.get('digest') or ''
        if a.get('name') == ASSET and digest.startswith('sha256:') and a['browser_download_url'].startswith(prefix):
            return release['tag_name'], a['browser_download_url'], digest[7:]
    return None


def install(data, sha256, addins):
    """Checks the package, then swaps both add-ins; any failure puts the old ones back."""
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError('o arquivo baixado não confere com o do GitHub')
    # Staging and old copies stay outside AddIns (same disk), so Fusion never lists them.
    work = tempfile.mkdtemp(prefix='IgorUpdate-', dir=os.path.dirname(addins))
    done = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                parts = n.replace('\\', '/').split('/')
                if parts[0] in ADDINS and '..' not in parts and ':' not in n:
                    z.extract(n, work)
        for n in ADDINS:
            if not os.path.isfile(os.path.join(work, n, n + '.manifest')):
                raise ValueError('pacote incompleto: ' + n)
        for n in ADDINS:
            dst, old = os.path.join(addins, n), os.path.join(work, n + '.old')
            had = os.path.isdir(dst)
            if had:
                os.rename(dst, old)
            done.append((dst, old if had else None))
            os.rename(os.path.join(work, n), dst)
    except Exception:
        for dst, old in reversed(done):
            shutil.rmtree(dst, ignore_errors=True)
            if old:
                os.rename(old, dst)
        raise
    finally:
        # A failed rollback leaves the only copy of the old add-in in `work`: keep it then.
        if not any(old and os.path.isdir(old) and not os.path.isdir(dst) for dst, old in done):
            shutil.rmtree(work, ignore_errors=True)


def due(now):
    try:
        with open(STAMP) as f:
            return now - float(f.read()) > 86400
    except (OSError, ValueError):
        return True


def start():
    """Never blocks Fusion: the check runs in a thread, the question comes back through a custom event."""
    if os.path.basename(ROOT) != 'IgorSurface' or os.path.basename(os.path.dirname(ROOT)) != 'AddIns' or not due(time.time()):
        return
    import adsk.core
    app = adsk.core.Application.get()

    class Ask(adsk.core.CustomEventHandler):
        def notify(self, args):
            try:
                tag, url, sha = json.loads(args.additionalInfo)
                ok = app.userInterface.messageBox(
                    'Saiu a versão %s do IgorSurface e do IgorPattern.\nAtualizar agora?' % tag, 'IgorSurface',
                    adsk.core.MessageBoxButtonTypes.YesNoButtonType)
                if ok != adsk.core.DialogResults.DialogYes:
                    return
                install(get(url), sha, os.path.dirname(ROOT))
                app.userInterface.messageBox('Atualizado para %s. Feche e abra o Fusion para usar.' % tag, 'IgorSurface')
            except Exception as e:
                app.userInterface.messageBox('Não consegui atualizar. A versão atual continua instalada.\n\n%s' % e, 'IgorSurface')

    app.unregisterCustomEvent(EVENT)
    event, handler = app.registerCustomEvent(EVENT), Ask()
    event.add(handler)
    _keep[:] = [event, handler]

    def check():
        try:
            found = newer(json.loads(get('https://api.github.com/repos/%s/releases/latest' % REPO)), installed())
            os.makedirs(os.path.dirname(STAMP), exist_ok=True)
            with open(STAMP, 'w') as f:
                f.write(str(time.time()))
            if found:
                app.fireCustomEvent(EVENT, json.dumps(found))
        except Exception:
            pass  # offline or rate limited: try again at the next start
    threading.Thread(target=check, daemon=True).start()


def stop():
    if _keep:
        import adsk.core
        _keep[0].remove(_keep[1])
        adsk.core.Application.get().unregisterCustomEvent(EVENT)
        _keep.clear()
