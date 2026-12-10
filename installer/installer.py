"""Igor plugins installer: Fusion add-ins and SolidCraft plugins in one .exe. Build: installer/build.bat.
Silent use: IgorPlugins-Setup.exe --install fusion|solidcraft --log FILE (accepts the listed permissions)."""
import json, os, queue, shutil, subprocess, sys, tempfile, threading, zipfile

ADDINS = ('IgorSurface', 'IgorPattern')
PLUGINS = ('igor-scan-import', 'igor-surface', 'igor-pattern')
TITLE = 'IgorSurface + IgorPattern'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class Stop(Exception):
    """A problem the user can fix; the text is shown as is."""


def payload(*parts):
    return os.path.join(getattr(sys, '_MEIPASS', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'payload')), *parts)


# ---------- Fusion ----------

def install_fusion():
    root = os.path.join(os.environ['APPDATA'], 'Autodesk')
    base = next((os.path.join(root, n) for n in ('Autodesk Fusion 360', 'Autodesk Fusion')
                 if os.path.isdir(os.path.join(root, n))), None)
    if not base:
        raise Stop('Não achei o Fusion neste usuário. Abra o Fusion uma vez e tente de novo.')
    addins = os.path.join(base, 'API', 'AddIns')
    os.makedirs(addins, exist_ok=True)
    # Staging and old copies live outside AddIns (same disk), so Fusion never lists them as add-ins.
    work = tempfile.mkdtemp(prefix='IgorPlugins-', dir=os.path.join(base, 'API'))
    done = []
    try:
        for n in ADDINS:
            shutil.copytree(payload('fusion', n), os.path.join(work, n))
        for n in ADDINS:
            dst, old = os.path.join(addins, n), os.path.join(work, n + '.old')
            had = os.path.isdir(dst)
            if had:
                os.rename(dst, old)
            done.append((dst, old if had else None))
            os.rename(os.path.join(work, n), dst)
    except OSError as e:
        for dst, old in reversed(done):
            shutil.rmtree(dst, ignore_errors=True)
            if old:
                os.rename(old, dst)
        raise Stop('Não consegui copiar. Feche o Fusion e tente de novo.\nA versão anterior foi mantida.\n\n%s' % e)
    finally:
        # A failed rollback leaves the only copy of the old add-in here: keep the folder then.
        if not any(old and os.path.isdir(old) and not os.path.isdir(dst) for dst, old in done):
            shutil.rmtree(work, ignore_errors=True)
    return ('Instalado no Fusion:\n%s\n\nFeche e abra o Fusion. Depois: Utilities > Add-Ins > '
            'IgorSurface e IgorPattern > Run (marque "Run on Startup").' % addins)


# ---------- SolidCraft ----------

def find_cli():
    for v in ('ProgramFiles', 'ProgramW6432', 'LOCALAPPDATA'):
        for sub in ('SolidCraft', r'Programs\SolidCraft'):
            p = os.path.join(os.environ.get(v, ''), sub, 'solidcraft-cli.exe')
            if os.path.isfile(p):
                return p
    p = shutil.which('solidcraft-cli')
    if not p:
        raise Stop('Não achei o SolidCraft. Instale o SolidCraft e tente de novo.')
    return p


def window_open():
    """True when the desktop app runs; agent helpers (solidcraft.exe --cli ...) do not count."""
    r = subprocess.run(['powershell', '-NoProfile', '-Command',
                        "$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process -Filter \"name='solidcraft.exe'\" | "
                        "Where-Object { $_.CommandLine -notmatch '--cli' }).Count"],
                       capture_output=True, text=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise Stop('Não consegui verificar se o SolidCraft está aberto.\n%s' % r.stderr[-300:])
    return int(r.stdout.strip() or 0) > 0


class Host:
    """Minimal MCP client for an isolated headless SolidCraft process."""
    def __init__(self, cli, *folders):
        allow = [a for f in folders for a in ('--allow-path', f)]
        self.p = subprocess.Popen([cli, '--keep-plugin-approvals', 'mcp', '--headless'] + allow, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                                  creationflags=NO_WINDOW)
        self.q, self.n = queue.Queue(), 0
        threading.Thread(target=self._read, daemon=True).start()
        self.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                'clientInfo': {'name': 'igor-plugins-setup', 'version': '1'}})

    def _read(self):
        for line in self.p.stdout:
            self.q.put(line)
        self.q.put(None)

    def rpc(self, method, params):
        self.n += 1
        try:
            self.p.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params}) + '\n')
            self.p.stdin.flush()
            while True:
                line = self.q.get(timeout=180)
                if line is None:
                    raise Stop('O SolidCraft fechou no meio da instalação. Atualize o SolidCraft e tente de novo.')
                r = json.loads(line)
                if r.get('id') == self.n:
                    return r
        except queue.Empty:
            raise Stop('O SolidCraft demorou demais para responder.')
        except (OSError, ValueError) as e:
            raise Stop('Falha ao falar com o SolidCraft: %s' % e)

    def call(self, command, **params):
        r = self.rpc('tools/call', {'name': 'call_command', 'arguments': {'id': command, 'params': params}})
        res = r.get('result')
        text = ''.join(c.get('text', '') for c in res.get('content', [])) if res else json.dumps(r.get('error'))
        if not res or res.get('isError'):
            raise Stop('O SolidCraft recusou (%s):\n%s' % (command, text[:600]))
        return json.loads(text)

    def close(self):
        self.p.kill()
        self.p.wait()


def install_solidcraft(confirm):
    cli = find_cli()
    if window_open():
        raise Stop('O SolidCraft está aberto. Salve seu trabalho, feche o programa e clique de novo.')
    folder = payload('solidcraft')
    exports = os.path.join(os.path.expanduser('~'), 'Documents', 'IgorSurface')
    plugins = os.path.join(os.environ['LOCALAPPDATA'], 'SolidCraft', 'plugins')
    os.makedirs(plugins, exist_ok=True)
    host = Host(cli, folder, plugins)
    try:
        grants = {g.get('plugin') or g.get('id'): g for g in host.call('plugin.grants')['grants']}
        plan, lines = [], []
        for n in PLUGINS:
            path = os.path.join(folder, n + '.zip')
            with zipfile.ZipFile(path) as z:
                man = json.loads(z.read('plugin.json'))
            perm = man['runtime'].get('permissions') or {}
            known = {f['name']: f.get('folder') or f.get('path') for f in (grants.get(n) or {}).get('folders', [])}
            folders = [{'name': f['name'], 'path': known.get(f['name']) or exports, 'read': f.get('read', False),
                        'write': f.get('write', False)} for f in perm.get('files', [])]
            approve = {'command_groups': perm.get('command_groups', []), 'folders': folders}
            plan.append((n, path, host.call('plugin.install', path=path, dry_run=True)['approval'], approve))
            lines.append('• %s %s' % (man['name'], man['version']))
            lines += ['    pode abrir e exportar arquivos'] if approve['command_groups'] else []
            lines += ['    pode ler e gravar em: %s' % f['path'] for f in folders]
        if not confirm('Instalar no SolidCraft e aprovar estas permissões?\n\n' + '\n'.join(lines)):
            return None
        # Only after consent: a new session that may also use the approved folders.
        approved = [f['path'] for _, _, _, approve in plan for f in approve['folders']]
        for f in approved:
            os.makedirs(f, exist_ok=True)
        host.close()
        host = Host(cli, folder, plugins, *approved)
        for n, path, approval, approve in plan:
            host.call('plugin.install', path=path, approval=approval, approve=approve, replace=True)
        host.close()
        host = Host(cli, folder, plugins)  # a fresh session proves that the approvals were stored
        now = {g.get('plugin') or g.get('id'): g for g in host.call('plugin.grants')['grants']}
        bad = [n for n in PLUGINS if (now.get(n) or {}).get('status') != 'current']
        if bad:
            raise Stop('Instalei, mas o SolidCraft não confirmou: %s' % ', '.join(bad))
    finally:
        host.close()
    return 'Instalado no SolidCraft:\n\n%s\n\nAbra o SolidCraft: os botões aparecem na faixa.' % '\n'.join(lines)


# ---------- Window ----------

def window():
    import tkinter as tk
    import webbrowser
    from tkinter import messagebox
    bg = '#1E2430'
    w = tk.Tk()
    w.title(TITLE)
    w.configure(bg=bg, padx=28, pady=22)
    w.resizable(False, False)

    def run(job):
        w.configure(cursor='watch'); w.update()
        try:
            msg = job()
            if msg:
                messagebox.showinfo(TITLE, msg)
        except Stop as e:
            messagebox.showerror(TITLE, str(e))
        except Exception as e:
            messagebox.showerror(TITLE, 'Erro inesperado: %r' % e)
        finally:
            w.configure(cursor='')

    tk.Label(w, text=TITLE, fg='white', bg=bg, font=('Segoe UI', 20, 'bold')).pack()
    tk.Label(w, text='Scan → CAD e padrões em superfícies', fg='#C8D0DC', bg=bg, font=('Segoe UI', 11)).pack(pady=(0, 16))
    for text, color, cmd in (
            ('Instalar no Fusion', '#2F8FD8', lambda: run(install_fusion)),
            ('Instalar no SolidCraft', '#EF420D', lambda: run(lambda: install_solidcraft(lambda t: messagebox.askyesno(TITLE, t)))),
            ('Instagram @igor3dprint', '#3A4456', lambda: webbrowser.open('https://www.instagram.com/igor3dprint/'))):
        tk.Button(w, text=text, command=cmd, bg=color, fg='white', activebackground=color, relief='flat',
                  font=('Segoe UI', 11, 'bold'), width=30, pady=7, cursor='hand2').pack(pady=4)
    if '--shot-test' in sys.argv:  # build check: the window opens, then closes by itself
        w.after(500, w.destroy)
    w.mainloop()


def main():
    if '--install' not in sys.argv:
        return window()
    target, log = sys.argv[sys.argv.index('--install') + 1], sys.argv[sys.argv.index('--log') + 1]
    try:
        msg, code = {'fusion': install_fusion, 'solidcraft': lambda: install_solidcraft(lambda t: True)}[target](), 0
    except Exception as e:
        msg, code = str(e) if isinstance(e, Stop) else repr(e), 1
    with open(log, 'w', encoding='utf-8') as f:
        f.write(msg)
    sys.exit(code)


if __name__ == '__main__':
    main()
