// The real app/voice/panel rendering path with only board IO replaced.
// Pass --frames to emit 18 consecutive raw 128x64 page-major buffers.
#include "fake/app_fixture.h"
#include <stdio.h>
using namespace worker;

static bool matches(pwoled::View view, unsigned ms=0, pwoled::Model provider=pwoled::CODEX) {
  uint8_t expected[1024]={};
  pwoled::drawDialog(expected,nowMs,provider,view,ms);
  draw(nowMs);
  return !memcmp(frame,expected,sizeof expected);
}
static void frames(bool output) {
  using namespace pwoled;
  struct Sample { View view; unsigned ms; };
  const Sample scenes[]={{HOME,0},{LISTEN,7180},{THINKING,4200},{READING,0},
      {REPLIED,0},{NO_REPLY,0},{HOLD,0},{FINISH,0},{TRANSCRIBE,0},{RECEIVED,0},
      {RETRY,0},{MIC_ERROR,0},{CLEAN_ERROR,0},{WAIT_LINK,0},{LOCAL_ONLY,0},
      {NEED_LOGIN,0},{LISTEN,9999}};
  for(auto v:scenes) {
    uint8_t guard[1026]={};
    guard[0]=guard[1025]=0xa5;
    for(unsigned t=0;t<=4080;t+=170) {
      drawDialog(guard+1,t,CODEX,v.view,v.ms);
      assert(guard[0]==0xa5 && guard[1025]==0xa5);
      for(int pageNo=0;pageNo<8;++pageNo)
        assert(guard[1+pageNo*128]==0 && guard[1+pageNo*128+127]==0);
    }
    if(output) assert(fwrite(guard+1,1024,1,stdout)==1);
  }
}
static void cycle(){
  nowMs=300;
  feed("PW DIAG\n");
  assert(Serial.log.str().find("PW ROOM CAP\nPW OLED CAP\n")!=string::npos);
  Serial.log.str("");
  feed("PW OLED CODEX THINK BAD\nPW OLED CODEX\nPW OLED CODEX READY\rPW KEY\n");
  assert(!displayLink.online(nowMs) && Serial.log.str().empty() && !requested);
  feed("PW OLED CODEX READY\n");
  assert(Serial.log.str()=="PW OLED OK\n");
  assert(matches(pwoled::WAIT_LINK));
  feed("PW ROOM 0 2 0 0 0 0 6\nPW VOICE ARM 1a2b3c4d\n");
  assert(matches(pwoled::HOME));
  button.down=button.voice=true;
  assert(matches(pwoled::HOLD));
  button.captured=true;
  nowMs=500;
  voice.hold(nowMs,true);
  const string ok="\r\nOK\r\n", idle="+QAUDRD: 0"+ok;
  const string inventory="+QFLST: \"UFS:other\",96"+ok;
  cell.at("AT+QAUDRD?",idle);voice.poll(nowMs,true);
  cell.at("AT+QFLST=\"UFS:*\"",inventory);voice.poll(++nowMs,true);
  cell.at("AT+QAUDRD=1,\"pv1a2b3c4d.wav\",13,0");voice.poll(++nowMs,true);
  cell.at("AT+QAUDRD?","+QAUDRD: 1"+ok);voice.poll(++nowMs,true);
  voice.poll(++nowMs,true);
  assert(voice.listening() && matches(pwoled::LISTEN,9998) && led[LED_BLUE]);
  nowMs=2120; feed("PW OLED CODEX THINK\n");
  assert(matches(pwoled::LISTEN,8382));
  button.down=button.voice=button.captured=false;
  cell.at("AT+QAUDRD=0","\r\n+QAUDRIND: 0,0"+ok);voice.poll(++nowMs,false);
  assert(matches(pwoled::FINISH) && !led[LED_BLUE]);
  cell.at("AT+QAUDRD?",idle);voice.poll(++nowMs,false);
  cell.at("AT+QFLST=\"UFS:*\"","+QFLST: \"UFS:pv1a2b3c4d.wav\",16384\r\n"+inventory);
  voice.poll(++nowMs,false);voice.poll(++nowMs,false);
  assert(matches(pwoled::TRANSCRIBE));
  feed("PW VOICE DONE 1a2b3c4d\n");
  cell.at("AT+QFLST=\"UFS:*\"","+QFLST: \"UFS:pv1a2b3c4d.wav\",16384\r\n"+inventory);
  voice.poll(++nowMs,false);
  cell.at("AT+QFDEL=\"UFS:pv1a2b3c4d.wav\"");voice.poll(++nowMs,false);
  cell.at("AT+QFLST=\"UFS:*\"",inventory);
  voice.poll(++nowMs,false);voice.poll(++nowMs,false);
  assert(!voice.active() && matches(pwoled::TRANSCRIBE));
  feed("PW OLED CODEX READY\nPW VOICE OK\n");
  assert(matches(pwoled::RECEIVED));
  feed("PW OLED CODEX THINK\nPW VOICE ARM 1a2b3c4e\n");
  nowMs+=1245; feed("PW OLED CODEX THINK\n");
  assert(matches(pwoled::THINKING,1245));
  feed("PW OLED CODEX SPEAK\n");assert(matches(pwoled::READING));
  feed("PW OLED CODEX ANSWER\n");assert(matches(pwoled::REPLIED));
  feed("PW OLED CODEX ERROR\n");assert(matches(pwoled::NO_REPLY));
  nowMs+=3000;
  feed("PW VOICE ARM 1a2b3c4e\nPW OLED OLLAMA READY\n");
  assert(matches(pwoled::HOME,0,pwoled::OLLAMA));
  feed("PW OLED CUSTOM OFFLINE\n");assert(matches(pwoled::NEED_LOGIN,0,pwoled::CUSTOM));
  feed("PW OLED LOCAL OFF\n");assert(matches(pwoled::LOCAL_ONLY,0,pwoled::LOCAL));
  feed("PW OLED CODEX READY\n");assert(matches(pwoled::HOME));
  busy=true;assert(!matches(pwoled::HOME));busy=false;
  replay=true;assert(!matches(pwoled::HOME));replay=false;
  state.pending=1;assert(!matches(pwoled::HOME));state.pending=0;
  pressure(80,2300);
  feed("PW VOICE ARM 1a2b3c4e\nPW OLED CODEX READY\nPW ROOM 0 2 0 0 0 0 6\n");
  assert(matches(pwoled::HOME));
  tap();tap();
  uint8_t expected[1024]={};
  pwoled::drawOffice(expected,room.totals());
  draw(nowMs);assert(!memcmp(frame,expected,sizeof expected));
  nowMs+=5000;
  feed("PW VOICE ARM 1a2b3c4e\nPW OLED CODEX READY\nPW ROOM 0 2 0 0 0 0 6\n");
  assert(matches(pwoled::HOME));
  nowMs+=5000;assert(!matches(pwoled::HOME) && !displayLink.online(nowMs));
  assert(cell.done() && !requested);
}
int main(int argc,char** argv) {
  bool output=argc==2 && !strcmp(argv[1],"--frames");
  frames(output);
  uint8_t summary[1024];
  pwoled::drawOffice(summary,pwroom::Counts{999,999,999,999,999,999,999});
  for(int i=0;i<8;i++)assert(!summary[i*128] && !summary[i*128+127]);
  pwoled::drawOffice(summary,pwroom::Counts{2,3,1,3,2,0,16});
  if(output)assert(fwrite(summary,1024,1,stdout)==1);
  cycle();
  if(!output)puts("OLED: 18 frame fixtures, 10 s clock, B1, handoff, model state, pad, timeout OK");
}
