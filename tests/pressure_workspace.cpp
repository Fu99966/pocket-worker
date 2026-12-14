// Physical samples + actual USB dispatcher + strict mock EC200U. No board IO.
#include "fake/app_fixture.h"
#include <stdio.h>
using namespace worker;
static const string arm="PW VOICE ARM 1a2b3c4d\n";
static const string note="PW VOICE MODE NOTE\n", meeting="PW VOICE MODE ROOM\n";
static const string switched="PW VOICE DOUBLE 1a2b3c4d\n";
static const string ok="\r\nOK\r\n", idle="+QAUDRD: 0"+ok, on="+QAUDRD: 1"+ok;
static const string inventory="+QFLST: \"UFS:other\",96"+ok;
static const string file="+QFLST: \"UFS:pv1a2b3c4d.wav\",1920044\r\n"+inventory;
static const string list="AT+QFLST=\"UFS:*\"";
static void match(pwoled::View view,pwoled::Input input,unsigned ms=0){
  uint8_t expected[1024]={};
  pwoled::drawDialog(expected,nowMs,pwoled::LOCAL,view,ms,input);
  draw(nowMs);
  assert(!memcmp(frame,expected,sizeof expected));
  for(int pageNo=0;pageNo<8;pageNo++)
    assert(!frame[pageNo*128] && !frame[pageNo*128+127]);
}
static void sync(const string &mode=note){
  feed(arm+mode); Serial.log.str("");
  pressure(80,50);
}
static void gestures(){
  nowMs=100;
  feed("PW DIAG\n");
  assert(Serial.log.str().find("PW OLED CAP\nPW PAD CAP\n")!=string::npos);
  feed("PW VOICE MODE ROOM extra\nPW VOICE MODE room\nPW VOICE MODE NOTE\r ROOM\n");
  assert(!voice.padOnline(nowMs) && !voice.roomMode());
  feed(note+"PW VOICE LISTEN 1a2b3c4d PAD_NOTE\nPW VOICE LISTEN 1a2b3c4d PAD_ROOM\nPW VOICE DOUBLE 1a2b3c4d\n");
  match(pwoled::CALIBRATE,pwoled::PAD_NOTE);
  pressure(80,2300);assert(pad.ready && !voice.active());
  // The channel is unarmed. Adding a token during a held press cannot record.
  pressure(3400,500);feed(arm+note);pressure(3400,600);
  assert(!voice.active() && cell.done());pressure(80,250);
  sync();
  jobs[0].issue="HTTP 403";
  match(pwoled::HOME,pwoled::PAD_NOTE);
  jobs[0].issue=nullptr;
  // A single tap, noise, or two widely separated taps do not record or toggle.
  for(int i=0;i<10;i++){pressure(3300,20);pressure(80,20);}
  tap();pressure(80,750);tap();pressure(80,750);
  assert(Serial.log.str().empty() && !voice.active() && !voice.padPending());
  // No external Room connection required, nor any UART command.
  sync();assert(!room.online(nowMs));tap();
  pressure(3400,170);assert(Serial.log.str()==switched && !voice.active());
  pressure(80,260);
  assert(Serial.log.str()==switched && !voice.active() && cell.done());
  // Mode changes only after the host accepts the toggle.
  match(pwoled::HOME,pwoled::PAD_NOTE);
  feed("PW OLED LOCAL ANSWER\n"+meeting);match(pwoled::HOME,pwoled::PAD_ROOM);
  feed("PW OLED LOCAL READY\n");
  feed("PW ROOM 1 1 0 0 0 0 0\n");count=1;
  sync(meeting);tap();tap();
  assert(Serial.log.str()==switched && due(nowMs,logUntil));
  // Reject partial gestures spanning a token, mode change, blocked device, or timeout.
  sync();tap();feed(meeting);tap();
  assert(Serial.log.str().empty() && !voice.active());
  sync();tap();feed("PW VOICE ARM abcdef12\n");Serial.log.str("");tap();
  assert(Serial.log.str().empty());sync();
  busy=true;pressure(3400,500);busy=false;pressure(3400,500);
  assert(!voice.active());pressure(80,250);
  pressure(80,3600);feed(arm);pressure(3400,700);
  assert(!voice.padOnline(nowMs) && !voice.active());
  pressure(80,250);
  sync();pressure(3400,380);pressure(80,230);
  assert(!voice.active() && voice.padFirst()); // no recording on release tail
  pressure(80,800);assert(!voice.padFirst());
}
static void capture(){
  // A long second press can only toggle the mode. A fresh third press
  // after release owns the recording from preflight through CLEAN.
  sync();pressure(600,40);pressure(80,40);pressure(3400,60);
  assert(Serial.log.str()==switched && !voice.active());
  feed(meeting);
  for(int i=0;i<6;i++){
    feed(arm+meeting);
    pressure(3400,1000);
    assert(!voice.active() && cell.done());
  }
  assert(Serial.log.str().rfind(switched)==0);
  pressure(80,200);Serial.log.str("");
  pressure(3400,400); assert(!voice.active() && voice.padPending());
  feed(note); // During the hold, before recorder preflight. Keep original room.
  pressure(3400,70);assert(voice.preparing() && voice.fromPad() && voicePressed());
  match(pwoled::HOLD,pwoled::PAD_ROOM);
  cell.at("AT+QAUDRD?",idle);voice.poll(nowMs,voicePressed());
  cell.at(list,inventory);voice.poll(++nowMs,voicePressed());
  cell.at("AT+QAUDRD=1,\"pv1a2b3c4d.wav\",13,0");voice.poll(++nowMs,voicePressed());
  cell.at("AT+QAUDRD?",on);voice.poll(++nowMs,voicePressed());
  voice.poll(++nowMs,voicePressed());
  assert(voice.listening() && voice.remaining(nowMs)==59998);
  assert(Serial.log.str()=="PW VOICE LISTEN 1a2b3c4d PAD_ROOM\n");
  match(pwoled::LISTEN,pwoled::PAD_ROOM,59998);assert(led[LED_BLUE]);
  // B1 cannot stop a pad capture and a late mode update cannot relabel it.
  key=1;pressure(3400,600);key=0;pressure(3400,100);feed(meeting+note);
  voice.poll(nowMs,voicePressed());
  assert(!requested && voice.listening() && voice.recordingRoom());
  pressure(80,190);assert(!voicePressed());
  cell.at("AT+QAUDRD=0","\r\n+QAUDRIND: 0,0"+ok);voice.poll(nowMs,voicePressed());
  match(pwoled::FINISH,pwoled::PAD_ROOM);assert(!led[LED_BLUE]);
  cell.at("AT+QAUDRD?",idle);voice.poll(++nowMs,false);
  cell.at(list,file);voice.poll(++nowMs,false);voice.poll(++nowMs,false);
  assert(Serial.log.str().find("PW VOICE FILE 1a2b3c4d\n")!=string::npos);
  feed("PW VOICE DONE 1a2b3c4d\n");
  cell.at(list,file);voice.poll(++nowMs,false);
  cell.at("AT+QFDEL=\"UFS:pv1a2b3c4d.wav\"");voice.poll(++nowMs,false);
  cell.at(list,inventory);voice.poll(++nowMs,false);voice.poll(++nowMs,false);
  assert(Serial.log.str().find("PW VOICE CLEAN 1a2b3c4d\n")!=string::npos);
  assert(!voice.active() && !voiceMarker.magic && cell.done());
  match(pwoled::TRANSCRIBE,pwoled::PAD_ROOM);
  feed("PW VOICE OK\n");match(pwoled::RECEIVED,pwoled::PAD_ROOM);
}
static void timeout(){
  // Independent boot. Keep renewing ARM throughout a stuck pad, crossing millis wrap.
  pwvoice::Marker marker={};
  pwvoice::Voice v(marker);
  uint32_t t=UINT32_MAX-1300;
  v.control("MODE NOTE",t,true);v.control("ARM 1a2b3c4d",t,true);
  v.samplePad(t,false,true,false,false);
  v.samplePad(t+100,true,true,true,true);
  v.control("MODE ROOM",t+200,true); // A pending note must never become a room prompt.
  v.samplePad(t+449,true,true,true,true);assert(!v.active());
  v.samplePad(t+450,true,true,true,true);
  assert(v.preparing() && v.fromPad() && !v.recordingRoom());
  cell.at("AT+QAUDRD?",idle);v.poll(t+450,true);
  cell.at(list,inventory);v.poll(t+451,true);
  cell.at("AT+QAUDRD=1,\"pv1a2b3c4d.wav\",13,0");v.poll(t+452,true);
  cell.at("AT+QAUDRD?",on);v.poll(t+453,true);v.poll(t+454,true);
  assert(Serial.log.str().find("PW VOICE LISTEN 1a2b3c4d PAD_NOTE\n")!=string::npos);
  for(unsigned elapsed=1000;elapsed<60000;elapsed+=1000){
    v.control("ARM 1a2b3c4d",t+452+elapsed,true);
    v.poll(t+452+elapsed,true);
    assert(v.listening() && v.remaining(t+452+elapsed)==60000-elapsed);
  }
  v.poll(t+452+59999,true);assert(v.listening());
  cell.at("AT+QAUDRD=0");v.poll(t+452+60000,true);
  assert(v.stopping() && !v.listening());
  cell.at("AT+QAUDRD?",idle);v.poll(t+60453,true);
  cell.at(list,file);v.poll(t+60454,true);v.poll(t+60455,true);
  v.control("DONE 1a2b3c4d",t+60456,true);
  cell.at(list,file);v.poll(t+60456,true);
  cell.at("AT+QFDEL=\"UFS:pv1a2b3c4d.wav\"");v.poll(t+60457,true);
  cell.at(list,inventory);v.poll(t+60458,true);v.poll(t+60459,true);
  v.control("MODE NOTE",t+61000,true);v.control("ARM 11111111",t+61000,true);
  v.samplePad(t+61000,true,true,true,true);v.samplePad(t+61700,true,true,true,true);
  assert(!v.active() && !marker.magic && cell.done());
}
int main(){
  gestures();capture();timeout();
  puts("pressure workspace: ADC, double tap, ownership, OLED, WAV, 60s limit, clock wrap OK");
}
