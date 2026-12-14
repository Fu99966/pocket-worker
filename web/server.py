"""Pocket Worker console. Notes, discussion and voice controls stay on loopback."""
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import argparse
import io
import ipaddress
import json
import mimetypes
import os
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
import time

import segno
from .board import Board, WechatError, valid_wechat
from .reminders import DEFAULT_PATH, notify_mac, run_timers
from .tickets import Tickets
from .ticket_discovery import Discovery
from .voice import Voice
from .room import Room
from .chat import Conversation
from .oled import OledSync
from .workspace import Workspace

ROOT = Path(__file__).resolve().parent / 'static'
FILES = {'/', '/app.js', '/style.css', '/studio.js', '/cat.svg', '/tickets.js', '/tickets.css'}
FILES.update(('/workspace.js', '/workspace.css'))
ACTIONS = {'github', 'requests', 'demo', 'home', 'ack'}


def wifi():
    # Bind only to a private LAN address on this Mac, not to VPNs or WAN.
    if sys.platform == 'darwin':
        for iface in ['en0','en1']:
            p = subprocess.run(['/usr/sbin/ipconfig','getifaddr',iface],capture_output=True,text=True)
            if not p.returncode and (addr := p.stdout.strip()):
                if ipaddress.ip_address(addr).is_private:
                    return addr
    return ''


class App:
    def __init__(self, board, addr, port, tickets=None):
        self.tickets = tickets
        self.discovery = Discovery()
        self.voice = None
        self.workspace = None
        self.room = None
        self.chat = None
        self.timer_error = False
        self.board, self.addr, self.port = board, addr, port
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.limit = defaultdict(deque)
        self.pin = self.secret = ''
        self.expiry = 0

    def pairing(self):
        with self.lock:
            if time.monotonic() >= self.expiry:
                self.pin = f'{secrets.randbelow(1000000):06d}'
                self.secret = secrets.token_urlsafe(24)
                self.expiry = time.monotonic() + 300
            return self.pin,self.secret,int(self.expiry-time.monotonic())

    def pair(self, key, client):
        with self.lock:
            now = time.monotonic()
            tries = self.limit[client]
            while tries and now - tries[0] > 60:
                tries.popleft()
            if len(tries)>=6:
                return 429
            if (self.expiry > now and key and key.isascii() and
                    (secrets.compare_digest(key,self.pin) or secrets.compare_digest(key,self.secret))):
                tries.clear()
                self.expiry = 0
                return 200
            tries.append(now)
            return 403


class Handler(BaseHTTPRequestHandler):
    server_version = 'PocketWorker/1'
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(6)
        self.app = self.server.app
        self.local = self.server.server_address[0]=='127.0.0.1' and self.client_address[0]=='127.0.0.1'

    def send(self, code, data, kind='application/json', cookie=False):
        if kind == 'application/json':
            data = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'")
        if cookie:
            self.send_header('Set-Cookie',f'pw_console={self.app.token}; HttpOnly; SameSite=Strict; Path=/')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def fail(self,code,message):
        self.send(code,{'error':message})

    def valid_host(self):
        addr,port=self.server.server_address
        allowed={f'{addr}:{port}'}
        if self.local: allowed.add(f'localhost:{port}')
        return self.headers.get('Host','') in allowed

    def authenticated(self):
        if self.local: return True
        cookies = self.headers.get('Cookie','').split(';')
        token = 'pw_console='+self.app.token
        return any(c.isascii() and secrets.compare_digest(token,c.strip()) for c in cookies)

    def tickets(self, body=None):
        if not self.local:
            return self.fail(403,'开售提醒仅限本机使用')
        if self.app.tickets is None:
            return self.fail(503,'本机开售提醒服务尚未启动')
        try:
            store=self.app.tickets
            result=store.snapshot() if body is None else store.action(body)
        except ValueError as err:
            return self.fail(400,str(err))
        except OSError:
            return self.fail(503,'本机提醒文件无法读写，请检查磁盘和权限')
        self.send(200,dict(result,timerError=self.app.timer_error,
                           upcoming=self.app.discovery.preview()))

    def workspace(self, body=None):
        if not self.local:
            return self.fail(403,'语音笔记和讨论仅限本机使用')
        store = self.app.workspace
        if store is None:
            return self.fail(503,'本机笔记服务尚未启动')
        try:
            if body is not None and body.get('action') in ('mode','new') and self.app.voice:
                if self.app.voice.snapshot()['stage'] in ('listen','processing'):
                    return self.fail(409,'正在收音或转写，请稍后切换。')
            result = store.snapshot(full=True) if body is None else store.action(body)
        except ValueError as exc:
            return self.fail(400,str(exc))
        except (OSError, sqlite3.Error):
            return self.fail(503,'本机笔记库暂时不可用')
        return self.send(200,result)

    def do_GET(self):
        if not self.valid_host(): return self.fail(403,'地址无效')
        path=urlsplit(self.path).path
        if path in FILES:
            f=ROOT/('index.html' if path=='/' else path[1:])
            if not f.is_file(): return self.fail(404,'页面不存在')
            return self.send(200,f.read_bytes(),mimetypes.guess_type(f.name)[0] or 'application/octet-stream')
        if path=='/health':
            return self.send(200,{'service':'pocket-worker'})
        if not self.authenticated(): return self.fail(401,'需要连接码')
        if path=='/api/tickets':return self.tickets()
        if path=='/api/workspace':return self.workspace()
        if path=='/api/state':
            s=dict(self.app.board.snapshot())
            if not self.local:
                s.pop('wechat',None)
                s.pop('voice',None)
                s.pop('room',None)
                s.pop('chat',None)
                s.pop('oledChat',None)
                s.pop('workspace',None)
                s.pop('padCapture',None)
            else:
                if self.app.workspace is not None:
                    s['workspace']=self.app.workspace.snapshot()
                if self.app.chat is not None:
                    s['chat']=self.app.chat.snapshot()
                if self.app.voice is not None:
                    s['voice']=self.app.voice.snapshot()
                if self.app.room is not None:
                    s['room']=self.app.room.snapshot()
            s.update(local=self.local,now=time.time())
            return self.send(200,s)
        if self.local and path in ('/api/pairing','/api/qr'):
            url=f'http://{self.app.addr}:{self.app.port}/' if self.app.addr else ''
            pin,secret,ttl=self.app.pairing()
            if path=='/api/pairing':
                return self.send(200,{'url':url,'pin':pin if url else '','ttl':ttl})
            if url:
                buf=io.BytesIO()
                segno.make(url+'#pair='+secret,micro=False,error='m').save(buf,kind='png',scale=7,border=4)
                return self.send(200,buf.getvalue(),'image/png')
        self.fail(404,'未找到页面')

    def do_POST(self):
        if (not self.valid_host() or self.headers.get('Origin')!='http://'+self.headers.get('Host','')
                or self.headers.get('X-PW')!='1' or self.headers.get_content_type()!='application/json'):
            return self.fail(403,'请在原网页中操作')
        if self.path=='/api/chat/reset' and not self.local:
            return self.fail(403,'语音对话仅限本机使用')
        if self.path=='/api/voice/cancel' and not self.local:
            return self.fail(403,'语音提醒仅限本机使用')
        if self.path=='/api/workspace' and not self.local:
            return self.fail(403,'语音笔记和讨论仅限本机使用')
        ticket_route = self.path in ('/api/tickets','/api/tickets/find')
        if ticket_route and not self.local:
            return self.fail(403,'开售提醒仅限本机使用')
        if self.path=='/api/wechat' and not self.local:
            return self.fail(403,'请在本机配置微信')
        try:
            size=int(self.headers.get('Content-Length',0))
            if size<2 or size>(8192 if ticket_route or self.path=='/api/workspace' else 200): raise ValueError()
            body=json.loads(self.rfile.read(size))
            if not isinstance(body,dict): raise ValueError()
        except (ValueError,UnicodeError,RecursionError):
            return self.fail(400,'请求格式无效')
        if self.path=='/api/workspace': return self.workspace(body)
        if self.path=='/api/chat/reset':
            if (self.app.chat is None or set(body)!={'revision'}
                    or type(body.get('revision')) is not int or body['revision']<0):
                return self.fail(400,'请刷新本机对话页面')
            try:
                self.app.chat.reset(body['revision'])
            except ValueError:
                return self.fail(409,'对话刚刚更新，请刷新后重试。')
            return self.send(200,{'ok':True})
        if self.path=='/api/voice/cancel':
            if self.app.voice is None or set(body)!={'id'} or not isinstance(body['id'],str):
                return self.fail(400,'提醒参数无效')
            try:
                self.app.voice.tasks.cancel(body['id'])
            except (ValueError,OSError):
                return self.fail(409,'提醒未移除，请刷新页面再试')
            return self.send(200,{'ok':True})
        if self.path=='/api/tickets':return self.tickets(body)
        if self.path=='/api/tickets/find':
            try:
                return self.send(200,self.app.discovery.find(body))
            except ValueError as err:
                return self.fail(400,str(err))
        if self.path=='/api/wechat':
            action, token = body.get('action'), body.get('token')
            fields = {'action','token'} if action == 'set' else {'action'}
            if set(body) != fields or not valid_wechat(action, token):
                return self.fail(400,'微信参数无效')
            try:
                self.app.board.wechat(action, token)
            except WechatError as exc:
                return self.fail(409,str(exc))
            except (ValueError, OSError):
                return self.fail(409,'操作未确认，请检查白板状态')
            return self.send(200,{'ok':True})
        if self.path=='/api/pair':
            key=body.get('code','')
            if not isinstance(key,str):return self.fail(400,'请输入连接码')
            result=self.app.pair(key,self.client_address[0])
            if result!=200:
                return self.fail(result,'尝试次数过多，请稍后再试' if result==429 else '连接码有误或已过期，请在电脑上重新打开手机访问')
            return self.send(200,{'ok':True},cookie=True)
        if self.path!='/api/action':return self.fail(404,'未知操作')
        if not self.authenticated():return self.fail(401,'请重新配对')
        name=body.get('name')
        if not isinstance(name,str) or name not in ACTIONS:return self.fail(400,'未知操作')
        try: self.app.board.action(name)
        except ValueError as exc:return self.fail(409,str(exc))
        self.send(200,{'ok':True})


class Http(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True


def main():
    arg=argparse.ArgumentParser()
    arg.add_argument('--port',type=int,default=8787)
    arg.add_argument('--serial')
    arg.add_argument('--local',action='store_true')
    args=arg.parse_args()
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,lambda *x:stop.set())
    board=Board(args.serial)
    app=App(board,'' if args.local else wifi(),args.port,Tickets(DEFAULT_PATH,notify_mac))
    app.voice=Voice(board,app.tickets)
    app.chat=app.voice.chat=Conversation(app.voice.speaker)
    app.room=app.voice.room=Room(board, app.voice.speaker.say)
    app.workspace=app.voice.workspace=Workspace(app.voice.speaker)
    display=OledSync(board,app.chat,app.voice.speaker,app.workspace)
    oled=threading.Thread(target=display.run,args=(stop,),name='pw-oled',daemon=True)
    scheduler=threading.Thread(target=run_timers,args=(app,stop),name='pw-reminders',daemon=True)
    servers=[]
    try:
        for ip in filter(None,['127.0.0.1',app.addr]):
            server=Http((ip,args.port),Handler)
            server.app=app
            threading.Thread(target=server.serve_forever,daemon=True).start()
            servers.append(server)
            print(f'http://{ip}:{args.port}/',flush=True)
        board.start()
        scheduler.start()
        app.chat.start(stop)
        oled.start()
        app.voice.start(stop)
        app.room.start(stop)
        stop.wait()
    finally:
        stop.set()
        if oled.is_alive():oled.join(timeout=1)
        app.workspace.close()
        app.chat.close()
        if scheduler.is_alive():scheduler.join(timeout=5)
        for srv in servers:
            srv.shutdown()
            srv.server_close()
        board.close()

if __name__=='__main__':
    main()
