#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BukengPatcher - 一键补丁（不坑盒子 Library.dll）

用法：关闭 Word/BKOffice 后运行 -> 一键打补丁。
流程：定位 Library.dll -> 校验基线 sha256 -> 全部 expected 命中才写入 -> 自动备份 .bak。
"""
import hashlib, json, os, shutil, struct, sys
import tkinter as tk
from tkinter import ttk, messagebox

if getattr(sys, 'frozen', False):
    BASE = os.path.dirname(os.path.abspath(sys.executable))
    RES = getattr(sys, '_MEIPASS', BASE)
else:
    BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    RES = BASE
PROFILE_DIR = os.path.join(RES, 'profiles')
if not os.path.isdir(PROFILE_DIR):
    PROFILE_DIR = os.path.join(BASE, 'profiles')
CLIENT_ROOT = os.path.join(os.environ.get("APPDATA", ""), "BuKengLaoshi", "BKOffice2025")


def find_client_dll():
    if not os.path.isdir(CLIENT_ROOT):
        return None
    best = None
    for name in sorted(os.listdir(CLIENT_ROOT)):
        p = os.path.join(CLIENT_ROOT, name, "Library.dll")
        if os.path.isfile(p):
            best = p
    return best


def load_profiles():
    out = []
    if os.path.isdir(PROFILE_DIR):
        for n in sorted(os.listdir(PROFILE_DIR)):
            if n.endswith('.json'):
                try:
                    with open(os.path.join(PROFILE_DIR, n), 'r', encoding='utf-8') as f:
                        d = json.load(f)
                    d['_file'] = n
                    out.append(d)
                except Exception:
                    pass
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def apply_profile(path, prof, cd_seconds=None):
    """返回 (state, message)；state: patched/already/unknown/error"""
    data = bytearray(open(path, 'rb').read())
    cur = hashlib.sha256(data).hexdigest()
    if cur == prof['patched_sha256']:
        state = 'already'
    elif cur == prof['base_sha256']:
        state = 'base'
    else:
        return 'unknown', '文件 sha256 与基线不符：%s（版本可能已更新）' % cur[:16]
    if state == 'already' and cd_seconds is None:
        return 'already', '已经是补丁态（%s），无需重复' % cur[:16]
    if state == 'base':
        for p in prof['patches']:
            off = p['offset']; exp = bytes.fromhex(p['expected'])
            if bytes(data[off:off + len(exp)]) != exp:
                return 'error', '锚点校验失败 @0x%x，已中止（未写入任何字节）' % off
    if state == 'base':
        for p in prof['patches']:
            off = p['offset']; new = bytes.fromhex(p['patched'])
            data[off:off + len(new)] = new
    if cd_seconds is not None:
        off = prof['countdown_offset']
        raw = bytes(data[off:off + 8])
        try:
            old, = struct.unpack('<d', raw)
        except Exception:
            return 'error', '限时锚点不可读'
        if not (1 < old < 100000):
            return 'error', '限时锚点异常：%r' % old
        data[off:off + 8] = struct.pack('<d', float(cd_seconds))
    bak = path + '.bak'
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
    with open(path, 'wb') as f:
        f.write(data)
    return 'ok', '已写入补丁，新 sha256=%s（备份 %s）' % (hashlib.sha256(data).hexdigest()[:16], os.path.basename(bak))


def restore(path):
    bak = path + '.bak'
    if not os.path.exists(bak):
        return '没有备份文件 %s' % os.path.basename(bak)
    shutil.copy2(bak, path)
    return '已还原备份'


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('不坑盒子 一键补丁')
        self.geometry('720x480')
        self.profiles = load_profiles()
        self.dll = find_client_dll()
        self._build()
        self.refresh()

    def _build(self):
        pad = dict(padx=10, pady=5)
        ttk.Label(self, text='目标文件').grid(row=0, column=0, sticky='w', **pad)
        self.path_lbl = ttk.Label(self, text='', width=70)
        self.path_lbl.grid(row=0, column=1, sticky='w', **pad)
        ttk.Label(self, text='状态').grid(row=1, column=0, sticky='w', **pad)
        self.state_lbl = ttk.Label(self, text='')
        self.state_lbl.grid(row=1, column=1, sticky='w', **pad)
        ttk.Label(self, text='客户端限时(秒)').grid(row=2, column=0, sticky='w', **pad)
        self.cd = ttk.Entry(self, width=10)
        self.cd.grid(row=2, column=1, sticky='w', **pad)
        ttk.Label(self, text='留空=不改；120 为出厂值', foreground='#888').grid(row=2, column=1, sticky='e', **pad)

        bar = ttk.Frame(self)
        bar.grid(row=3, column=0, columnspan=2, sticky='w', **pad)
        ttk.Button(bar, text='一键打补丁', command=self.do_patch).pack(side='left', padx=4)
        ttk.Button(bar, text='还原备份', command=self.do_restore).pack(side='left', padx=4)
        ttk.Button(bar, text='刷新', command=self.refresh).pack(side='left', padx=4)
        ttk.Button(bar, text='打开目录', command=self.do_open).pack(side='left', padx=4)

        self.log = tk.Text(self, height=14, width=92)
        self.log.grid(row=4, column=0, columnspan=2, padx=10, pady=8)
        self.log.configure(state='disabled')

    def say(self, msg):
        self.log.configure(state='normal')
        self.log.insert('end', msg + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def refresh(self):
        self.dll = find_client_dll()
        if not self.dll:
            self.path_lbl.configure(text='未找到 Library.dll')
            self.state_lbl.configure(text='请确认已安装不坑盒子', foreground='#c33')
            return
        self.path_lbl.configure(text=self.dll)
        h = sha256(self.dll)
        prof = None
        for p in self.profiles:
            if h in (p['base_sha256'], p['patched_sha256']):
                prof = p; break
        if not prof:
            self.state_lbl.configure(text='未知基线 %s' % h[:16], foreground='#c33')
            self.cd.delete(0, 'end')
            return
        tag = '补丁态' if h == prof['patched_sha256'] else '基线态'
        self.state_lbl.configure(text='%s（%s / %s）' % (tag, prof.get('name', '?'), h[:16]), foreground='#0a7' if tag == '补丁态' else '#b60')
        try:
            off = prof['countdown_offset']
            raw = open(self.dll, 'rb').read()[off:off + 8]
            sec, = struct.unpack('<d', raw)
            self.cd.delete(0, 'end')
            self.cd.insert(0, str(int(sec)))
        except Exception:
            pass

    def do_patch(self):
        if not self.dll:
            messagebox.showerror('错误', '未找到 Library.dll'); return
        prof = None
        h = sha256(self.dll)
        for p in self.profiles:
            if h in (p['base_sha256'], p['patched_sha256']):
                prof = p; break
        if not prof:
            messagebox.showerror('错误', '当前 Library.dll 不在已知基线内'); return
        raw = self.cd.get().strip()
        cd = None
        if raw:
            try:
                cd = int(raw)
            except Exception:
                messagebox.showerror('错误', '限时必须是整数秒'); return
            if not (10 <= cd <= 86400):
                messagebox.showerror('错误', '限时范围 10–86400'); return
        try:
            state, msg = apply_profile(self.dll, prof, cd)
        except PermissionError:
            self.say('写入失败：文件被占用，请先关闭 Word/BKOffice')
            return
        except Exception as e:
            self.say('失败：%s' % e); return
        self.say(msg)
        self.refresh()

    def do_restore(self):
        if not self.dll:
            return
        try:
            self.say(restore(self.dll))
        except PermissionError:
            self.say('写入失败：请先关闭 Word/BKOffice')
        self.refresh()

    def do_open(self):
        os.startfile(CLIENT_ROOT if os.path.isdir(CLIENT_ROOT) else BASE)


if __name__ == '__main__':
    App().mainloop()
