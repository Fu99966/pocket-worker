// Real worker::sample() including its 10 ms gate. The fake modem rejects any
// unexpected command. No port, OLED hardware or network is opened.
#include "fake/app_fixture.h"
#include <stdio.h>
#include <utility>
using namespace worker;
static const string arm="PW VOICE ARM 1a2b3c4d\n";
static const string note="PW VOICE MODE NOTE\n", meeting="PW VOICE MODE ROOM\n";
static const string switched="PW VOICE DOUBLE 1a2b3c4d\n";
static bool jitter=false;
static uint32_t startAt=0;
static void drive(int raw,unsigned duration){
  static const unsigned intervals[]={1,4,2,3,1,5,1,2,4};
  static unsigned step=0;
  level=raw;
  while(duration){
    unsigned dt=jitter?intervals[step++%9]:1;
    if(dt>duration)dt=duration;
    nowMs+=dt;duration-=dt;
    bool before=voice.active();sample();
    if(!before && voice.active())startAt=nowMs;
  }
}
static void armIdle(){
  feed(arm+note);Serial.log.str("");
  drive(80,180);
  assert(voice.armed(nowMs) && voice.padOnline(nowMs));
}
static void two(unsigned press,unsigned gap){
  drive(3400,press);drive(80,gap);drive(3400,press);drive(80,220);
}
static void headerTag(const char *label){
  uint8_t expected[1024]={};
  pocket_face::Screen screen(expected);
  pwoled::header(screen,pwoled::LOCAL,label);
  draw(nowMs);
  assert(!memcmp(frame,expected,256)); // actual header, first 16 pixel rows
}
// Both gestures occur under the same recording lease. A second ARM or
// clearing a pending recording must not be required to return to ROOM.
static void roundTrip(){
  for(bool irregular:{false,true}){
    jitter=irregular;
    for(unsigned press:{100u,160u,200u,250u,290u}){
      for(unsigned gap:{80u,100u,200u,300u,450u}){
        feed(arm+meeting);drive(2,240);
        for(bool entering:{false,true}){
          Serial.log.str("");
          drive(4030,press);drive(2,gap);drive(4020,press);drive(2,90);
          assert(Serial.log.str()==switched && !voice.active() && !startAt);
          feed(entering?meeting:note);
          drive(2,1000);
          feed(arm+(entering?meeting:note));
          drive(2,1000);
          assert(voice.roomMode()==entering && !voice.padPending() && !voice.active());
          headerTag(entering?"ROOM":"NOTE");
          assert(!led[LED_BLUE] && cell.done());
        }
      }
    }
  }
}
static void secondPressIsConsumed(){
  for(bool irregular:{false,true}){
    jitter=irregular;
    for(unsigned first:{40u,50u,170u,370u,390u})
    for(unsigned gap:{40u,70u,250u,700u})
    for(unsigned ackDelay:{0u,500u}){
      armIdle();
      // 600 is only 13% above the calibrated zero, below the voice threshold.
      drive(first>170?3400:600,first);drive(80,gap);
      assert(Serial.log.str().empty());
      if(gap>=70)assert(voice.padFirst());
      for(unsigned i=0;i<9 && Serial.log.str().empty();i++) drive(3400,10);
      assert(Serial.log.str()==switched && !voice.active() && !voice.padFirst());
      drive(3400,ackDelay);
      assert(Serial.log.str()==switched && !voice.active());
      feed(meeting);
      headerTag("ROOM");
      // Keep renewing the same lease. A switch must consume the whole hold,
      // even with a transient pressure dropout and continued host heartbeats.
      for(int second=0;second<6;second++){
        feed(arm+meeting);
        drive(3400,500);drive(80,20);drive(3400,480);
        assert(!voice.active() && !startAt && cell.done());
      }
      const auto log=Serial.log.str();
      assert(log.find(switched)==0 && log.rfind(switched)==0);
      drive(80,200);
      assert(!voice.padPending() && !voice.active());
    }
  }
}
static void checkWithoutRecording(){
  armIdle();
  feed("PW PAD CHECK\n");
  assert(checkTaps);
  headerTag("NOTE TEST");
  for(int second=0;second<6;second++){
    feed(arm+note);
    drive(4030,1000);
    assert(!voice.active() && checkTaps && !startAt);
  }
  drive(2,300);
  assert(!voice.padFirst());
  Serial.log.str("");
  drive(4030,160);drive(2,120);headerTag("NOTE 1/2");
  drive(4030,130);
  assert(Serial.log.str()==switched);
  feed(meeting);drive(4030,800);
  assert(checkTaps && !voice.active());
  drive(2,250);
  assert(!checkTaps && !voice.active());
  headerTag("ROOM");
  armIdle();
  feed("PW PAD CHECK\n");
  drive(4030,280);checkAt=nowMs-180001;
  drive(4030,700);
  assert(!voice.active() && checkTaps);
  drive(2,220);
  assert(!voice.active() && !checkTaps);
}
static void switching(){
  jitter=false;
  armIdle();tap();tap();
  assert(Serial.log.str()==switched);
  // Replaying the original heartbeat is not a switch confirmation.
  feed(arm+note);
  drive(3400,1700);
  assert(!voice.active() && !voice.padPending());
  feed(meeting);
  drive(3400,550);
  assert(!voice.active()); // too late, release is mandatory
  drive(80,220);
  armIdle();
  key=1;drive(80,150);headerTag("MIC"); // B1 stays independent
  key=0;busy=true;drive(80,150);busy=false;
  infoUntil=nowMs;
  armIdle();
  drive(3400,300);headerTag("NOTE");
  drive(80,750);
  assert(!voice.active());
  // Hold again immediately after the two taps. Count a full, confirmed
  // 350 ms in the new mode, even if MODE arrives after 500 ms of pressure.
  armIdle();
  drive(3400,200);drive(80,100);drive(3400,200);drive(80,70);
  assert(Serial.log.str()==switched);
  drive(3400,500);
  assert(!voice.active());
  feed(meeting);
  drive(3400,190);headerTag("ROOM");
  drive(80,20);drive(3400,140); // a transient dropout must not split a hold
  assert(!voice.active());
  drive(3400,10);
  assert(voice.preparing() && voice.fromPad() && voice.recordingRoom());
  assert(Serial.log.str()==switched && cell.done());
  headerTag("ROOM");
}
int main(int argc,char **argv){
  drive(80,2400);assert(pad.ready);armIdle();
  if(argc==4){
    jitter=atoi(argv[3]);
    uint32_t base=nowMs;
    two(atoi(argv[1]),atoi(argv[2]));
    printf("%s ms / %s ms / %s ms, jitter=%u: %s at +%u ms, double=%u\n",
      argv[1],argv[2],argv[1],unsigned(jitter),voice.active()?"TALK":"no TALK",
      startAt?startAt-base:0,unsigned(Serial.log.str()==switched));
    return voice.active()||Serial.log.str()!=switched;
  }
  for(bool irregular:{false,true}){
    jitter=irregular;
    for(auto times:{std::pair<unsigned,unsigned>{200,100},{250,70},{160,120},{170,260}}){
      armIdle();
      two(times.first,times.second);
      assert(!voice.active() && !startAt && Serial.log.str()==switched && cell.done());
      feed(meeting);drive(80,180);
    }
    armIdle();
    drive(3400,200);drive(80,800);drive(3400,160);drive(80,700);
    assert(!voice.active() && Serial.log.str().empty());
    armIdle();
    for(int i=0;i<12;i++){drive(3400,20);drive(80,40);}
    assert(!voice.active() && Serial.log.str().empty());
  }
  roundTrip();
  secondPressIsConsumed();
  checkWithoutRecording();
  switching();
  puts("pressure edges: sample gate, jitter, taps, noise, MODE timeout, immediate hold, OLED OK");
}
