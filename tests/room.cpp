// clang++ -std=c++11 -Itests/fake tests/room.cpp -o .work/room && .work/room
// Run the actual USB dispatcher, pressure filter, button logic and OLED renderer.
// No serial ports. The existing strict fake rejects any unsolicited modem IO.
#include "fake/app_fixture.h"
static const string ack="PW ROOM OK\n";
static const string report="PW ROOM TAP\n";
static const string fresh="PW ROOM 3 8 9 2 1 0 5\r\n";
static void parsing() {
  nowMs=200;
  feed("PW DIAG\n");
  assert(Serial.log.str().find("PW WX STATE ")<Serial.log.str().find("PW VOICE CAP\nPW ROOM CAP\n"));
  assert(Serial.log.str().find("PW VOICE CAP\nPW ROOM CAP\n")!=string::npos);
  Serial.log.str("");
  for(auto s:{"","1","1 2 3 4 5 6","1 2 3 4 5 6 7 8","1 2 3 4 5 6 7 ",
              "1  2 3 4 5 6 7","1 2 3 4 5 6 -1","2 1 3 4 5 6 7",
              "1 2 3 4 5 6 1000","1 2 3 4 5 6 +1","0 0 1\r2 3 4 5 6",
              "0 0 0 0 0 0 0 title","ROOM","TAP","CAP","B1","KEY","DEMO"}){
    feed(string("PW ROOM ")+s+"\n");
    assert(!worker::room.online(nowMs));
  }
  feed("PW ROOM "+string(80,'9')+"\n");
  feed("PW ROOM 0 0 0 0 0 0 "+string(1,'\0')+"1\n");
  assert(!worker::room.online(nowMs));
  feed("PW ROOM 999 999 999 999 999 999 999");
  assert(!worker::room.online(nowMs));
  feed("\n");
  assert(worker::room.visible(nowMs) && Serial.log.str()==ack);
  nowMs+=4999;feed(fresh);
  assert(worker::room.visible(nowMs));
  ++nowMs;
  assert(!worker::room.visible(nowMs) && worker::room.online(nowMs));
  nowMs+=5000;
  assert(worker::room.visible(nowMs));
  feed("PW ROOM OFF?\n");
  nowMs+=1998;
  assert(worker::room.online(nowMs));
  assert(!worker::room.online(++nowMs));
  nowMs=UINT32_MAX-3000;feed(fresh);
  assert(worker::room.online(3998));
  assert(!worker::room.online(3999));
  nowMs=4000;feed(fresh);feed("PW ROOM OFF\n");
  assert(!worker::room.online(nowMs) && Serial.log.str()==ack+ack+ack+ack);
  Serial.log.str("");
}
static void gestures() {
  using namespace worker;
  pressure(80,2300);
  assert(pad.ready && !pad.held);
  count=3;
  tap();
  assert(!due(nowMs,logUntil)); // original offline behaviour
  logUntil=nowMs;
  feed(fresh);Serial.log.str("");
  pressure(80,20);
  for(int i=0;i<15;i++){pressure(3500,20);pressure(0,20);}
  assert(Serial.log.str().empty());
  tap();assert(Serial.log.str().empty() && due(nowMs,logUntil));
  tap();assert(Serial.log.str()==report);
  tap();tap();assert(Serial.log.str()==report); // cooldown
  pressure(80,3100);
  feed(fresh);
  tap();pressure(80,800);tap();
  assert(Serial.log.str()==report+ack);
  pressure(3500,800);
  assert(!due(nowMs,logUntil) && historyIndex>0);
  pressure(80,200);tap();
  feed("PW ROOM OFF\n");feed(fresh);tap();
  busy=true;tap();tap();busy=false;
  replay=true;tap();tap();replay=false;
  assert(Serial.log.str()==report+ack+ack);
  tap();tap();assert(Serial.log.str()==report+ack+ack+report);
  pressure(80,7100);tap();tap();
  assert(Serial.log.str()==report+ack+ack+report && !room.online(nowMs));
}
static void screen() {
  using namespace worker;
  uint8_t expected[1024]={};
  auto office=[&]{
    room.draw(expected,nowMs,voice.armed(nowMs),pad.ready);
    draw(nowMs);
    return !memcmp(expected,frame,sizeof expected);
  };
  logUntil=infoUntil=summaryUntil=nowMs;
  feed(fresh);assert(office() && !led[LED_BLUE]);
  auto has=[&](int x,int y,const char *s){
    uint8_t ref[1024]={};pocket_face::Screen p={ref};
    p.text(x,y,s);
    for(int j=y;j<y+7;++j)for(int i=x;i<128;++i){
      int offset=j/8*128+i;
      assert(!((ref[offset]^frame[offset])&(1u<<(j%8))));
    }
  };
  has(49,13,"RUN 9 Q 2");has(49,23,"REVIEW 1");
  has(49,33,"BLOCKED 0");has(49,43,"ACCEPTED 5");
  feed("PW ROOM 999 999 999 999 999 999 999\n");
  assert(office());has(49,13,"RUN 999 Q 999");has(49,43,"ACCEPTED 999");
  feed("PW ROOM 0 0 0 0 0 0 0\n");
  assert(office());has(49,43,"ACCEPTED 0");
  feed("PW VOICE ARM 1a2b3c4d\n");
  assert(office());has(1,57,"HOLD B1 TALK / PAD x2");
  state.pending=1;assert(!office());state.pending=0;
  jobs[0].issue="NO AT";assert(!office());jobs[0].issue=nullptr;
  page=2;assert(!office());page=0;
  replay=true;assert(!office());replay=false;
  busy=true;assert(!office());busy=false;
  button.down=button.voice=true;assert(!office());button.down=button.voice=false;
  logUntil=nowMs+500;assert(!office());logUntil=nowMs;
  infoUntil=nowMs+500;assert(!office());infoUntil=nowMs;
  assert(office());
  nowMs+=5000;assert(!office());
  feed("PW ROOM OFF\n");assert(!office());
}
int main() {
  parsing();gestures();screen();
  assert(cell.done());
  puts("room: USB, lease, pressure, OLED and priority checks passed");
}
