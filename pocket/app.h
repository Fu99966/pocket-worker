#include <Arduino.h>
#include "panel.h"
#include "pressure.h"
#include "face.h"
#include "dialog.h"
#include "room.h"
#include "pwparse.h"
#include "journal.h"
#if !defined(STM32F413xx)
#error Select NUCLEO-F413ZH
#endif
static_assert(A1==PC0 && USER_BTN==PC13 && D0==PG9 && D1==PG14, "Unexpected board pinout");
HardwareSerial cell(PG9,PG14);
void uiTick();
#include "network.h"
#include "push.h"
#include "voice.h"

namespace worker {
PagerPanel oled;
Pressure pad;
pwroom::Room room;
pwoled::Link displayLink;
uint32_t officeUntil=0;
pwvoice::Button button;
volatile pwvoice::Marker voiceMarker __attribute__((section(".noinit")));
pwvoice::Voice voice(voiceMarker);
// Only the last contact transitions, in volatile memory for ST-LINK diagnosis.
// No voice, host identifiers, or personal data are written to the event buffer.
struct PadEdge { uint32_t ms; uint16_t adc, flags; };
volatile PadEdge padEdges[32]={};
uint8_t nextEdge=0;
uint16_t edgeFlags=0;
bool checkTaps=false,checkRoom=false;
uint32_t checkAt=0;
PwState state;
pwwx::Notifier wx;
bool testing=false;
uint8_t frame[1024];
char json[16384];
bool linked=false, busy=false, replay=false, storeOK=true, clockOK=false;
uint8_t page=0, checking=0;
struct Job {
  uint32_t next=0, last=0, good=0; uint8_t errors=0;
  const char *issue=nullptr;
  const char *name;
  Job(const char* s):name(s){}
};
Job jobs[2]={Job("GITHUB"),Job("REQUESTS")};
struct Visit {uint8_t kind=0; char result[16]={};};
Visit history[12];
uint8_t count=0, head=0, historyIndex=0;
uint32_t passes=0, errors=0, changes=0, displayAt=0, sampleAt=0, fullAt=0, diagAt=0;
uint32_t demoAt=0, logUntil=0, infoUntil=0, clockAt=0, clockSec=0, summaryUntil=0;
const char* info="";
bool requested=false, updated=false;
bool voiceAvailable(){ return !busy && !replay && !wx.sending(); }
bool voicePressed(){
  return voice.fromPad() ? pad.ready && pad.held : button.down && digitalRead(USER_BTN);
}
bool due(uint32_t now,uint32_t by){return int32_t(now-by)>=0;}
void hint(const char *s){info=s;infoUntil=millis()+1800;}
void persist(){
  storeOK=pwSave(state);
  Serial.println(storeOK?"PW SAVE OK":"PW SAVE FAILED");
}
void diag(){
  char line[180];
  snprintf(line,sizeof line,"PW RUN ms=%lu OLED=%s pad=%u/%u B1=%u page=%u live=%lu fail=%lu pending=%u demo=%u busy=%u status=%s release=%s",
    (unsigned long)millis(),linked?"3C":"NA",pad.raw,pad.ready,digitalRead(USER_BTN),page,
    (unsigned long)passes,(unsigned long)errors,state.pending,replay,busy || voice.active(),state.status,state.tag);
  Serial.println(line);
  snprintf(line,sizeof line,"PW WX STATE %s %s %d",wx.state(),wx.last.name,wx.last.code);
  Serial.println(line);
  Serial.println("PW VOICE CAP");
  Serial.println("PW ROOM CAP");
  Serial.println("PW OLED CAP");
  Serial.println("PW PAD CAP");
}
void action(uint8_t n){
  uint32_t now=millis();
  logUntil=summaryUntil=now;
  if(n==2){
    if(wx.sending())return;
    replay=true;demoAt=now;page=0;
    Serial.println("PW DEMO history v2.34.1 -> v2.34.2 (offline sample)");
    return;
  }
  if(replay){replay=false;hint("DEMO DONE");Serial.println("PW DEMO EXIT");return;}
  if(n==1){page=(page+1)%4;infoUntil=now;return;}
  if(state.pending){
    uint8_t bit=state.pending&1?1:2;
    state.pending&=~bit;persist();hint("READ");return;
  }
  if(busy){hint("CHECKING...");return;}
  int j=page==2?1:0;
  Job &job=jobs[j];
  if((job.last && now-job.last<15000) || (job.issue && (!strcmp(job.issue,"HTTP 403") || !strcmp(job.issue,"HTTP 429")) && !due(now,job.next))){
    hint("PLEASE WAIT");return;
  }
  job.next=now;requested=true;hint("CHECK NOW");
}
void sample(){
  uint32_t now=millis();
  if(now-sampleAt<10)return;
  sampleAt=now;
  pad.sample(analogRead(PC0));
  auto event=button.sample(digitalRead(USER_BTN),voice.armed(now) && !replay,voice.active(),now);
  switch(event){
    case pwvoice::SHORT: action(0); break;
    case pwvoice::PAGE: action(1); break;
    case pwvoice::DEMO: action(2); break;
    case pwvoice::TALK: voice.hold(now,voiceAvailable()); displayAt=now; break;
    case pwvoice::RELEASE: if(!voice.fromPad())voice.release(); displayAt=now; break;
    default: break;
  }
  const bool freePad=pad.ready && voiceAvailable() && !button.down &&
    !digitalRead(USER_BTN) && !voice.active();
  const bool modern=voice.padOnline(now);
  const bool wasActive=voice.active();
  const bool first=voice.padFirst();
  // A local bench check can only inhibit recording. Never expire it on
  // a held pad. End after a confirmed switch and lift, or three minutes.
  if(checkTaps && !pad.contact && !pad.held && !pad.firm() && !voice.padPending()
     && (now-checkAt>=180000 || (modern && voice.roomMode()!=checkRoom)))
    checkTaps=false;
  voice.samplePad(now,pad.ready && pad.held,freePad && voice.feedback(now)!=pwvoice::PROCESSING,
                  !checkTaps && pad.firm(),pad.contact);
  if((!wasActive && voice.active()) || first!=voice.padFirst())displayAt=now;
  const uint16_t flags=pad.contact | (pad.held<<1) | (pad.firm()<<2) | (voice.padFirst()<<3)
    | (voice.roomMode()<<4) | (voice.active()<<5) | (checkTaps<<6) | (busy<<7)
    | (modern<<8) | (voice.armed(now)<<9) | (voice.padPending()<<10);
  if(pad.ready && flags!=edgeFlags){
    volatile PadEdge &e=padEdges[nextEdge];
    e.adc=pad.raw;e.flags=flags;e.ms=now;
    nextEdge=(nextEdge+1)%32;
    edgeFlags=flags;
  }
  // Do not let a workspace tap also launch the legacy Room report/history.
  const bool canReport=freePad && !modern && voice.feedback(now)==pwvoice::CLEAR;
  const auto gesture=room.sample(now,pad.ready && pad.held,canReport);
  if(gesture==pwroom::REPORT){
    Serial.println("PW ROOM TAP");
    logUntil=now;
    if(displayLink.online(now)){officeUntil=now+5000;displayAt=now;}
    else hint("REPORT ON MAC");
  }
  if(!modern && !replay && gesture==pwroom::HISTORY && count){
    int pct=constrain((int(pad.raw)-int(pad.base))*100/(4095-int(pad.base)),30,100);
    historyIndex=(pct-30)*(count-1)/70;
    logUntil=now+3500;
  }
}
void wxControl(const char *value){
  const bool ready=!busy && !voice.active() && !voice.padPending() && !button.down && !digitalRead(USER_BTN);
  const char *verb=nullptr;
  bool ok=false;
  if(!strncmp(value,"SET ",4)){
    verb="SET";ok=ready && wx.bind(value+4);
  }else if(!strcmp(value,"TEST")){
    verb="TEST";ok=ready && !replay && wx.startTest();
    if(ok)testing=busy=true; // send only from run(), never inside uiTick()
  }else if(!strcmp(value,"ON")){
    verb="ON";ok=ready && !replay && wx.enable();
  }else if(!strcmp(value,"OFF")){
    verb="OFF";ok=ready && wx.disable();
  }else if(!strcmp(value,"CLEAR")){
    verb="CLEAR";ok=ready && wx.clear();
  }
  if(!verb)return;
  diag();
  Serial.print("PW WX ACK ");Serial.print(verb);Serial.println(ok?" OK":" ERR");
}
void push(int task,const char *before,const char *after){
  diag();
  wx.submit(task,before,after,pwwx::post);
  hint(!strcmp(wx.last.name,"ACCEPTED")?"WECHAT QUEUED":"CHECK WECHAT SETUP");
}
void usb(){
  static char line[64];static size_t used=0;
  static bool drop=false, cr=false;
  for(int i=0; i<48 && Serial.available();++i){
    char c=Serial.read();
    if(cr && c!='\n')drop=true; // allow CRLF, never splice two tokens
    cr=c=='\r';
    if(cr)continue;
    if(c!='\n'){
      if(c<' ' || c>'~' || used>=sizeof(line)-1)drop=true;
      else if(!drop)line[used++]=c;
      continue;
    }
    if(drop){drop=false;used=0;pwwx::wipe(line,sizeof line);continue;}
    line[used]=0;used=0;
    if(!strncmp(line,"PW VOICE ",9))voice.control(line+9,millis(),voiceAvailable() && !button.down);
    else if(!strncmp(line,"PW WX ",6))wxControl(line+6);
    else if(!strncmp(line,"PW OLED ",8)){
      if(displayLink.control(line+8,millis()))Serial.println("PW OLED OK");
    }
    else if(!strncmp(line,"PW ROOM ",8)){
      const auto now=millis();
      if(room.control(line+8,now) && room.online(now))Serial.println("PW ROOM OK");
    }else if(!strcmp(line,"PW DIAG"))diag();
    else if(!strcmp(line,"PW PAD CHECK") && !voice.active() && !voice.padPending()){
      checkTaps=true;checkAt=millis();checkRoom=voice.roomMode();
      Serial.println("PW PAD CHECK OK");
    }
    else if(!voice.active() && !voice.padPending() && !button.down && !digitalRead(USER_BTN)){
      if(!strcmp(line,"PW DEMO"))action(2);
      if(!strcmp(line,"PW PAGE"))action(1);
      if(!strcmp(line,"PW KEY"))action(0);
      if(!strcmp(line,"PW HOME")) {page=0;replay=false;logUntil=infoUntil=summaryUntil=millis();}
    }
    pwwx::wipe(line,sizeof line);
  }
}
void draw(uint32_t now){
  char l1[24]={},l2[24]={},foot[28]={};
  const char* title="POCKET WORKER   / 4G";
  const char* a=l1; const char* b=l2; const char* f=foot;
  uint8_t mode=0;
  bool office=false,dialog=false;
  const bool hasMac=displayLink.online(now);
  const auto phase=displayLink.stage();
  const bool inChat=hasMac && (phase==pwoled::THINK || phase==pwoled::SPEAK ||
                              phase==pwoled::ANSWER || phase==pwoled::ERROR_STATE);
  pwoled::View view=pwoled::HOME;
  pwoled::Input input=pwoled::BLUE_KEY;
  if(phase==pwoled::THINK)view=pwoled::THINKING;
  else if(phase==pwoled::SPEAK)view=pwoled::READING;
  else if(phase==pwoled::ERROR_STATE)view=pwoled::NO_REPLY;
  else if(phase==pwoled::ANSWER)view=pwoled::REPLIED;
  bool fault=jobs[0].issue || jobs[1].issue;
  const bool down=button.down;
  const uint32_t pressAt=button.pressed;
  const auto notice=voice.feedback(now);
  const bool padHold=!checkTaps && voice.padPreparing(now) && !down && !voice.active();
  const bool speaking=voice.active() || padHold || (button.voice && down) ||
    (!busy && !replay && notice!=pwvoice::CLEAR);
  if(speaking){
    // The recorder owns the screen until the microphone and file are safe.
    // An OK from the voice channel is a handoff, not an AI answer.
    dialog=true;
    officeUntil=now;
    if(padHold)input=voice.padTargetRoom()?pwoled::PAD_ROOM:pwoled::PAD_NOTE;
    else if(voice.fromPad() && !(button.voice && down))
      input=voice.recordingRoom()?pwoled::PAD_ROOM:pwoled::PAD_NOTE;
    if(voice.trouble())view=voice.stopping()?pwoled::MIC_ERROR:pwoled::CLEAN_ERROR;
    else if(voice.listening())view=pwoled::LISTEN;
    else if(padHold || voice.preparing() || (button.voice && down && !button.captured))view=pwoled::HOLD;
    else if(voice.stopping())view=pwoled::FINISH;
    else if(voice.active() || notice==pwvoice::PROCESSING)view=pwoled::TRANSCRIBE;
    else if(notice==pwvoice::FAILURE)view=pwoled::RETRY;
    else if(!inChat)view=notice==pwvoice::SUCCESS?pwoled::RECEIVED:pwoled::FINISH;
  }else if(down && now-pressAt>=1000){
    title="POCKET WORKER / B1";
    a=now-pressAt>=4000?"DEMO":now-pressAt>=1300?"NEXT PAGE":"HOLD...";
    b="RELEASE B1";f="HOLD 4S FOR DEMO";mode=4;
  }else if(wx.sending()){
    title="WECHAT / 4G";a=testing?"TEST MESSAGE":"NEW ALERT";b="SENDING...";mode=1;f="PUSHPLUS / CLAWBOT";
  }else if(replay){
    bool alert=now-demoAt>=2400;
    title="DEMO / OFFLINE";
    a=alert?"NEW RELEASE!":"CHECKING...";
    b=alert?"v2.34.2":"v2.34.1";
    f=alert?"B1: MARK READ":"REQUESTS / SAMPLE"; mode=alert?5:1;
  }else if(!down && !busy && !page && voice.padOnline(now) && due(now,infoUntil)){
    // The pad stays useful when 4G jobs or the optional Room feed are offline.
    dialog=true;
    input=voice.roomMode()?pwoled::PAD_ROOM:pwoled::PAD_NOTE;
    if(!pad.ready)view=pwoled::CALIBRATE;
    else if(voice.padFirst())view=pwoled::ONE_TAP;
    else if(checkTaps)view=pwoled::TAP_TEST;
    else if(!inChat || voice.showMode(now))view=voice.armed(now)?pwoled::HOME:pwoled::WAIT_LINK;
  }else if(inChat && !down && !busy && !state.pending && !page &&
           due(now,logUntil) && due(now,officeUntil) && due(now,infoUntil)){
    dialog=true;
  }else if(!due(now,logUntil) && count){
    Visit &v=history[(head+11-historyIndex)%12];
    title="SHIFT / HISTORY";a=jobs[v.kind].name;b=v.result;
    snprintf(foot,sizeof foot,"VISIT %u OF %u",historyIndex+1,count);mode=4;
  }else if(page==3 || !due(now,summaryUntil)){
    title=clockOK?"SHIFT / TODAY":"SHIFT / THIS BOOT";
    snprintf(l1,sizeof l1,"OK %lu",(unsigned long)passes);
    snprintf(l2,sizeof l2,"FAIL %lu",(unsigned long)errors);
    snprintf(foot,sizeof foot,"CHANGES %lu  NEW %u",(unsigned long)changes,!!(state.pending&1)+!!(state.pending&2));mode=4;
  }else if(page){
    int i=page-1;Job &j=jobs[i];title=i?"02 / PSF REQUESTS":"01 / GITHUB STATUS";
    a=j.issue?j.issue:j.good?"LIVE":"WAITING";
    b=i?state.tag:state.status;if(!b[0])b="--";
    mode=j.issue?3:0;
    if(busy && checking==i){a="CHECKING...";mode=1;}
    if(j.good)snprintf(foot,sizeof foot,"LAST OK %lum AGO",(unsigned long)((now-j.good)/60000));
    else f="B1: CHECK NOW";
  }else if(state.pending){
    bool stat=state.pending&1;
    title=stat?"GITHUB / CHANGED":"REQUESTS / NEW";
    a=stat?"STATUS UPDATE":"NEW RELEASE!";
    b=stat?state.status:state.tag;mode=2;f="B1: MARK READ";
  }else if(busy){
    mode=1;a=jobs[checking].name;b="CHECKING...";f="EC200U / CONNECTING";
  }else if(fault){
    int k=jobs[0].issue?0:1;Job &j=jobs[k];mode=3;
    a=j.issue;
    snprintf(l2,sizeof l2,"RETRY %lus",(unsigned long)(due(now,j.next)?0:(j.next-now+999)/1000));
    f=(strstr(j.issue,"MODEM")||strstr(j.issue,"NO AT"))?"J401 POWER / D0 D1":k?"REQUESTS / HOLD B1":"GITHUB / HOLD B1";
  }else if(!down && hasMac && storeOK && due(now,infoUntil)){
    // Keep the speech prompt stable. Double-tapping the pad calls up the
    // counters for five seconds in place of unattended page cycling.
    office=!due(now,officeUntil) && room.online(now);
    dialog=!office;
    if(!voice.armed(now))view=pwoled::WAIT_LINK;
    else if(phase==pwoled::OFF)view=pwoled::LOCAL_ONLY;
    else if(phase==pwoled::OFFLINE)view=pwoled::NEED_LOGIN;
  }else if(!down && storeOK && due(now,infoUntil) && room.visible(now)){
    office=true;
  }else{
    a=passes?"ON DUTY":"STARTING...";
    b=state.tag[0]?state.tag:state.status[0]?state.status:"EC200U";
    f="B1 CHECK / HOLD PAGE";
  }
  if(!speaking){
    if(!replay && !down && !due(now,infoUntil))f=info;
    else if(!storeOK)f="STORAGE / RAM ONLY";
    else if(voiceAvailable() && voice.armed(now) && !down)f="HOLD B1 TO TALK";
    else if(!replay && !down && !page && !state.pending && !busy && (now/4000)%2)f="HOLD B1 4S FOR DEMO";
  }
  if(dialog)pwoled::drawDialog(frame,now,displayLink.model(),view,
      view==pwoled::LISTEN?voice.remaining(now):displayLink.elapsed(now),input);
  else if(office && hasMac)pwoled::drawOffice(frame,room.totals());
  else if(office)room.draw(frame,now,voice.armed(now),pad.ready);
  else drawFace(frame,now,mode,title,a,b,f);
  digitalWrite(LED_BUILTIN,passes && !fault && !replay);
  digitalWrite(LED_BLUE,speaking?voice.listening():((mode==1 || mode==2 || mode==5) && ((now/340)&1)));
  digitalWrite(LED_RED,voice.trouble() || (!replay && (fault || state.pending)) || (replay && mode==5));
}
void tick(){
  sample();usb();
  uint32_t now=millis();
  if(due(now,diagAt)){diagAt=now+5000;diag();}
  // Give stop and read-complete priority over a full OLED refresh.
  if(voice.listening() && !voicePressed())return;
  if(!due(now,displayAt))return;
  displayAt=now+150;
  if(!linked)linked=oled.connect();
  draw(now);
  bool full=now-fullAt>=3500;
  if(linked)linked=oled.write(frame,full,sample);
  if(full)fullAt=now;
  if(!linked)displayAt=now+1300;
}
uint32_t nextDay=0,nextReport=0;
void syncClock(){
  int h,m,s;
  if(!pwClock(h,m,s))return;
  clockSec=h*3600+m*60+s;clockAt=millis();
  uint32_t report=(86400+21*3600-clockSec)%86400;
  if(!clockOK || int32_t(nextDay-clockAt)>3000){
    nextDay=clockAt+(86400-clockSec)*1000;
    nextReport=clockAt+report*1000;
  }
  clockOK=true;
}
void visit(int i){
  Job &j=jobs[i];checking=i;busy=true;displayAt=millis();tick();
  const char* e=pwGet(i,json,sizeof json);
  char value[24]={};uint64_t id=0;
  if(!e && !(i?pwRelease(json,value,sizeof value,id):pwStatus(json,value,sizeof state.status)))e="BAD JSON";
  if(!e)syncClock();
  uint32_t now=millis();
  j.issue=e;j.last=now;
  if(e){
    ++errors;
    if(j.errors<3)++j.errors;
    uint32_t delayMs=j.errors==1?30000:j.errors==2?120000:600000;
    if(!strncmp(e,"HTTP ",5))delayMs=3600000;
    j.next=now+delayMs;
  }else{
    ++passes;j.good=now;j.errors=0;j.next=now+(i?900000:300000);
    bool first=i?!state.id:!state.status[0];
    bool changed=i?id!=state.id:strcmp(state.status,value)!=0;
    if(first || changed){
      char previous[24];strcpy(previous,i?state.tag:state.status);
      if(!first){++changes;state.pending|=1u<<i;}
      if(i){state.id=id;strcpy(state.tag,value);}else strcpy(state.status,value);
      persist();
      if(wx.startChange(first,changed,storeOK,replay))push(i,previous,value);
    }
  }
  Visit &v=history[head];v.kind=i;snprintf(v.result,sizeof v.result,"%.15s",e?e:value);
  if(count<12)++count;
  head=(head+1)%12;
  Serial.print("PW ");Serial.print(j.name);Serial.print(e?" FAIL ":" OK ");Serial.println(v.result);
  busy=false;displayAt=now;diag();
}
void run(){
  tick();
  if(voice.active()){
    const bool wasListening=voice.listening();
    voice.poll(millis(),voicePressed());
    if(wasListening!=voice.listening()){
      digitalWrite(LED_BLUE,voice.listening());
      displayAt=millis();
    }
    return;
  }
  voice.poll(millis(),false);
  if(testing){
    push(-1,nullptr,nullptr);
    testing=busy=false;displayAt=millis();diag();
    return;
  }
  uint32_t now=millis();
  if(clockOK){
    if(due(now,nextDay)){nextDay+=86400000;passes=errors=changes=0;}
    if(due(now,nextReport)){nextReport+=86400000;summaryUntil=now+30000;}
  }
  if(replay && now-demoAt>60000)replay=false;
  if(!busy && !replay && !button.voice && !voice.padPending() && !checkTaps &&
     !(pad.ready && voice.padOnline(now) && pad.raw>=pad.base+(4095-pad.base)/10)){
    if(due(now,jobs[0].next))visit(0);
    else if(due(now,jobs[1].next))visit(1);
  }
}
void start(){
  pinMode(USER_BTN,INPUT_PULLDOWN);pinMode(PC0,INPUT_ANALOG);
  pinMode(LED_BUILTIN,OUTPUT);pinMode(LED_BLUE,OUTPUT);pinMode(LED_RED,OUTPUT);
  analogReadResolution(12);Serial.begin(115200);cell.begin(115200);
  voice.recover(millis());
  oled.begin();Serial.println("PW BOOT PocketWorker 1.5.3 / F413ZH");
  Serial.println(pwLoad(state)?"PW JOURNAL RESTORED":"PW JOURNAL NEW");
  jobs[0].next=millis()+2400;jobs[1].next=jobs[0].next+30000;
  diagAt=millis()+900;
}
} // worker
void uiTick(){worker::tick();}
void setup(){worker::start();}
void loop(){worker::run();}
