"""python -m audarr_sync [gui|pair|run|status]. No Audarr server is started."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from .client import CLIENT_VERSION, Mirror, Transport, pair, save_json
from audarr_protocol import wire


def default_home():
    return Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local'/'state'))) / 'AudarrSync'


class Runner:
    def __init__(self, home):
        self.home=Path(home);self.home.mkdir(parents=True,exist_ok=True)
        self.lock=(self.home/'running.lock').open('a+b')
        try:
            if os.name=='nt':
                import msvcrt
                self.lock.seek(0);self.lock.write(b'0');self.lock.flush();self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.lock.close();raise ValueError('AudarrSync is already running with this configuration')
        self.config=json.loads((self.home/'connection.json').read_text(encoding='utf-8'))
        self.transport=Transport(self.config,lambda:save_json(self.home/'connection.json',self.config))
        self.mirror=Mirror(self.config,self.home/'mirror.json',self.transport)
        self.stop=threading.Event();self.wake=threading.Event();self.paused=False;self.message='Connecting';self.thread=None

    def start(self):
        threading.Thread(target=self.transport.run,daemon=True,name='sync-connection').start()
        self.thread=threading.Thread(target=self.run,daemon=True,name='sync-mirror');self.thread.start()

    def run(self):
        while not self.stop.is_set():
            if not self.paused and self.transport.online.is_set():
                delay=max(60,int(self.config.get('interval',900)))
                try:
                    approval=self.home/'removal-approval.json'
                    if approval.exists():
                        value=json.loads(approval.read_text(encoding='utf-8'))
                        if time.time()-value.get('created',0)<86400:self.mirror.allow_large_removal=value.get('plan')
                    self.message='Checking source library';self.mirror.cycle();self.message=self.mirror.message
                    if approval.exists():approval.unlink()
                except Exception as error:
                    self.message=str(error)[:1000]
                    if isinstance(error,(ConnectionError,TimeoutError)) or not self.transport.online.is_set():delay=15
                save_json(self.home/'status.json',{'version':CLIENT_VERSION,'message':self.message,
                    'updated':time.time(),'last_success':self.mirror.state.get('last_success'),'progress':self.mirror.progress})
                self.wake.wait(delay);self.wake.clear()
            else:
                self.message='Paused' if self.paused else self.transport.message
                self.wake.wait(1);self.wake.clear()

    def close(self):
        self.stop.set();self.mirror.stop.set();self.transport.stop.set();self.wake.set()
        if self.transport.socket:
            try:self.transport.socket.close()
            except Exception:pass


def gui(home):
    import tkinter as tk
    from tkinter import filedialog,messagebox,ttk
    root=tk.Tk();root.title('AudarrSync · Library mirror');root.geometry('700x630');root.minsize(600,560)
    frame=ttk.Frame(root,padding=28);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='AudarrSync',font=('Segoe UI',25,'bold')).pack(anchor='w')
    ttk.Label(frame,text='Your library, at home and away.',font=('Segoe UI',12)).pack(anchor='w',pady=(4,18))
    ttk.Label(frame,text='A receive-only mirror. Source deletions move mirrored files into a local recovery folder.\nFiles you add yourself are never removed. Nothing is shared back.',wraplength=620).pack(anchor='w',pady=(0,18))
    runner=[None]
    def start():
        try:
            runner[0]=Runner(home);runner[0].start();show_status()
        except Exception as error:messagebox.showerror('Could not start AudarrSync',str(error))
    content=ttk.Frame(frame);content.pack(fill='both',expand=True)
    def show_status():
        for child in content.winfo_children():child.destroy()
        app=runner[0]
        ttk.Label(content,text=app.config['name'],font=('Segoe UI',15,'bold')).pack(anchor='w',pady=(0,10))
        ttk.Label(content,text='Destination: '+app.config['folder'],wraplength=620).pack(anchor='w')
        ttk.Label(content,text='Connection fingerprint: '+wire.fingerprint(app.config['private_key'],app.config['peer_public']),
                  wraplength=620).pack(anchor='w',pady=(8,0))
        if app.config.get('test_max_files'):
            ttk.Label(content,text='LIMITED TEST · up to %d files / %.0f MB · removals disabled' %
                      (app.config['test_max_files'],app.config.get('test_max_bytes',150_000_000)/1_000_000),
                      wraplength=620,foreground='#9b6200').pack(anchor='w',pady=(10,0))
        state=tk.StringVar();details=tk.StringVar()
        ttk.Label(content,textvariable=state,wraplength=620,font=('Segoe UI',11)).pack(anchor='w',pady=20)
        ttk.Label(content,textvariable=details,wraplength=620).pack(anchor='w')
        buttons=ttk.Frame(content);buttons.pack(anchor='w',pady=20)
        def now():app.wake.set()
        def pause():
            app.paused=not app.paused;app.mirror.stop.set() if app.paused else app.mirror.stop.clear()
            pause_button.configure(text='Resume' if app.paused else 'Pause');app.wake.set()
        ttk.Button(buttons,text='Check now',command=now).pack(side='left',padx=(0,8))
        pause_button=ttk.Button(buttons,text='Pause',command=pause);pause_button.pack(side='left')
        def review():
            p=app.mirror.progress;count=p.get('planned_removals',0)
            if not count:messagebox.showinfo('Source removals','No source removals are waiting for review.');return
            paths='\n'.join(p.get('removal_paths',[])[:20])
            if messagebox.askyesno('Review source removals','Move %d mirrored files into recovery?\n\n%s\n\nLocal edits remain protected.'%(count,paths)):
                app.mirror.allow_large_removal=p.get('removal_plan');app.wake.set()
        ttk.Button(content,text='Review source removals…',command=review).pack(anchor='w')
        ttk.Label(content,text='Removed and replaced files are kept in:\n'+str(app.mirror.internal/'recovery')+'\nRecovery files are not automatically purged.',wraplength=620).pack(anchor='w',pady=20)
        def tick():
            state.set(app.mirror.message if app.message=='Checking source library' else app.message)
            p=app.mirror.progress
            details.set('%d source files · %d copied · %d unchanged\n%s'%(p.get('source_files',0),p.get('copied',0),p.get('unchanged',0),app.transport.message))
            root.after(1000,tick)
        tick()
    if (home/'connection.json').exists():start()
    else:
        ttk.Label(content,text='1. In Audarr → Buddies, invite a new sync computer and share your entire library.').pack(anchor='w')
        ttk.Label(content,text='2. Paste the invitation below, then approve this computer back in Audarr.').pack(anchor='w',pady=(4,12))
        code=tk.Text(content,height=4,wrap='word');code.pack(fill='x')
        ttk.Label(content,text='Name this mirror').pack(anchor='w',pady=(12,4))
        name=ttk.Entry(content);name.insert(0,socket.gethostname()+' · AudarrSync');name.pack(fill='x')
        folder=tk.StringVar()
        ttk.Label(content,text='Destination folder (use a dedicated, empty folder)').pack(anchor='w',pady=(12,4))
        row=ttk.Frame(content);row.pack(fill='x');ttk.Entry(row,textvariable=folder).pack(side='left',fill='x',expand=True)
        ttk.Button(row,text='Choose…',command=lambda:folder.set(filedialog.askdirectory() or folder.get())).pack(side='left',padx=(8,0))
        def connect():
            try:
                if not folder.get():raise ValueError('Choose a destination folder')
                value=pair(code.get('1.0','end').strip(),folder.get(),name.get())
                save_json(home/'connection.json',value);start()
            except Exception as error:messagebox.showerror('Could not connect',str(error))
        ttk.Button(content,text='Connect mirror',command=connect).pack(anchor='w',pady=20)
    def close():
        if runner[0]:runner[0].close()
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',close);root.mainloop()


def main():
    parser=argparse.ArgumentParser(description='AudarrSync: a standalone, one-way library mirror')
    parser.add_argument('--config',type=Path,default=default_home());parser.add_argument('--version',action='version',version=CLIENT_VERSION)
    sub=parser.add_subparsers(dest='command');sub.add_parser('gui');sub.add_parser('run');sub.add_parser('status');sub.add_parser('review-removals')
    approval=sub.add_parser('approve-removals');approval.add_argument('--plan',required=True)
    setup=sub.add_parser('pair');setup.add_argument('--folder',required=True);setup.add_argument('--name',default=socket.gethostname()+' · AudarrSync')
    args=parser.parse_args();home=args.config.expanduser().resolve()
    try:
        if args.command=='pair':
            if (home/'connection.json').exists():raise ValueError('Already paired. Use a separate config directory for another mirror.')
            import getpass
            code=getpass.getpass('Paste the Audarr buddy invitation (hidden): ')
            save_json(home/'connection.json',pair(code,args.folder,args.name));print('Paired. Run AudarrSync and approve this computer in Audarr → Buddies.');return
        if args.command=='status':
            path=home/'status.json';print(path.read_text(encoding='utf-8') if path.exists() else 'No completed sync attempts yet.');return
        if args.command in ('review-removals','approve-removals'):
            status=json.loads((home/'status.json').read_text(encoding='utf-8'));progress=status.get('progress',{})
            if args.command=='review-removals':
                print(json.dumps({key:progress.get(key) for key in ('planned_removals','removal_paths','removal_plan')},indent=2));return
            if not progress.get('planned_removals') or args.plan!=progress.get('removal_plan') or time.time()-status['updated']>86400:
                raise ValueError('Review the current removal plan first; this approval is stale or does not match')
            save_json(home/'removal-approval.json',{'plan':args.plan,'created':time.time()})
            print('Approved this exact removal plan for the next check. Files will move to recovery.');return
        if args.command=='run':
            app=Runner(home);app.start()
            try:
                while not app.stop.wait(1):pass
            except KeyboardInterrupt:app.close()
        else:gui(home)
    except Exception as error:
        print('AudarrSync:',str(error),file=sys.stderr);sys.exit(1)


if __name__=='__main__':main()
