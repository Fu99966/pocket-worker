"""No external requests. A private loopback server and fake clock per test."""
import http.client
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from web.reminders import MAC_NOTIFY, notify_mac, run_timers
from web.server import App, Handler, Http
from web.tickets import Tickets


class ConsoleHandler(Handler):
    def setup(self):
        super().setup()
        if self.server.lan:
            self.local = False


class TicketHttpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'tickets.json'
        self.clock = 1797000000
        self.board = Mock()
        self.board.snapshot.return_value={'wechat':{'state':'on'}}
        self.notify = Mock(return_value=True)
        self.srv = Http(('127.0.0.1', 0), ConsoleHandler)
        self.srv.lan = False
        self.host = '127.0.0.1:'+str(self.srv.server_port)
        self.srv.app = App(self.board, '', self.srv.server_port, Tickets(
            self.path, self.notify, lambda:self.clock))
        t = threading.Thread(target=self.srv.serve_forever, args=(.01,), daemon=True)
        t.start()
        self.addCleanup(t.join, 1.0)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.event = dict(action='save',title='开售联调',url='https://detail.damai.cn/item.htm?id=003',
                          at=self.clock+600,lead=5)

    def call(self, body=None, route='/api/tickets', **overrides):
        headers={'Host':self.host,'X-PW':'1','Origin':'http://'+self.host,
                 'Content-Type':'application/json'}
        headers.update(overrides)
        conn=http.client.HTTPConnection('127.0.0.1',self.srv.server_port,timeout=2)
        try:
            conn.request('GET' if body is None else 'POST',route,
                         None if body is None else json.dumps(body).encode(),headers)
            res=conn.getresponse()
            self.assertEqual(res.getheader('Cache-Control'),'no-store')
            return res.status,json.loads(res.read())
        finally:
            conn.close()

    def test_local_only(self):
        for h in ({'X-PW':'0'},{'Host':'invalid'},{'Origin':'http://example.org'},
                  {'Content-Type':'text/plain'}):
            self.assertEqual(self.call(self.event,**h)[0],403)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.call(self.event)[0],200)
        self.srv.lan=True
        cookie={'Cookie':'pw_console='+self.srv.app.token}
        self.assertEqual(self.call(**cookie)[0],403)
        self.assertEqual(self.call(self.event,**cookie)[0],403)
        self.assertNotIn('开售联调',str(self.call(route='/api/state',**cookie)))
        self.board.wechat.assert_not_called()
        self.board.action.assert_not_called()

    def test_calendar_roundtrip(self):
        self.assertEqual(self.call()[1]['items'],[])
        code, payload = self.call(self.event)
        self.assertEqual(code,200)
        entry=payload['items'][0]
        self.assertTrue(entry['read'])
        self.assertEqual(self.call(self.event)[0],400)
        self.assertEqual(self.call(dict(self.event,id=entry['id'],title='音乐会',lead=1))[0],200)
        stop=threading.Event()
        self.clock+=540
        self.notify.side_effect=lambda *a: stop.set() or True
        loop=threading.Thread(target=run_timers,args=(self.srv.app,stop),daemon=True)
        loop.start()
        loop.join(1)
        self.assertTrue(stop.is_set())
        self.assertEqual(self.call()[1]['items'][0]['early'],'sent')
        self.srv.app.tickets=Tickets(self.path,self.notify,lambda:self.clock)
        self.srv.app.tickets.tick()
        self.notify.assert_called_once()
        self.assertTrue(self.call(dict(action='ack',id=entry['id']))[1]['items'][0]['read'])
        self.assertFalse(self.call(dict(action='delete',id=entry['id']))[1]['items'])
        self.assertFalse(self.board.mock_calls)

    def test_discovery_is_read_only_and_local(self):
        route='/api/tickets/find'
        body={'query':'音乐会'}
        self.srv.app.discovery.find = Mock(return_value={'rows':[], 'note':''})
        self.assertEqual(self.call(body,route=route),(200,{'rows':[], 'note':''}))
        self.assertEqual(self.call(route=route)[0],404)
        for h in ({'X-PW':'0'}, {'Host':'other.local'}, {'Origin':'https://another.invalid'}):
            self.assertEqual(self.call(body,route=route,**h)[0],403)
        self.srv.lan=True
        cookie={'Cookie':'pw_console='+self.srv.app.token}
        self.assertEqual(self.call(body,route=route,**cookie)[0],403)
        self.assertNotIn('upcoming', self.call(route='/api/state',**cookie)[1])
        self.srv.app.discovery.find.assert_called_once_with(body)
        self.assertFalse(self.path.exists())
        self.notify.assert_not_called()
        self.board.wechat.assert_not_called()

    def test_reject_credential_params_and_oversize(self):
        for url in ['https://damai.cn.bad.test','http://damai.cn','https://damai.cn/?token=secret']:
            code,data=self.call(dict(self.event,url=url))
            self.assertEqual(code,400)
            self.assertNotIn('secret',str(data))
        self.assertEqual(self.call(dict(self.event,title='x'*9000))[0],400)
        self.assertEqual(self.call(dict(self.event,action='enable'))[0],400)
        self.assertEqual(self.call(dict(self.event,url='https://www.taopiaopiao.com/?showId=23'))[1]['items'][0]['platform'],'淘票票')
        self.assertFalse(self.board.mock_calls)

    @patch('web.reminders.sys.platform','darwin')
    @patch('web.reminders.subprocess.run')
    def test_local_notifier_uses_arguments(self,run):
        run.return_value.returncode=0
        text='来自双引号"的音乐会'
        self.assertTrue(notify_mac(text,'时间提醒'))
        self.assertEqual(run.call_args.args[0],['/usr/bin/osascript','-',text,'时间提醒'])
        self.assertEqual(run.call_args.kwargs['input'],MAC_NOTIFY)
        run.side_effect=subprocess.TimeoutExpired('osascript',4)
        self.assertFalse(notify_mac(text,'时间提醒'))
