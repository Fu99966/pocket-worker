// clang++ -std=c++11 -Itests/fake tests/voice.cpp -o /tmp/pw-voice && /tmp/pw-voice
// No hardware or network. The strict fake fails any unexpected AT command.
#include <Arduino.h>
#include "../pocket/voice.h"
using namespace pwvoice;
using std::string;
static const string ok="\r\nOK\r\n", idle="+QAUDRD: 0"+ok, busy="+QAUDRD: 1"+ok;
static const string inventory="+QFLST: \"UFS:unrelated.wav\",1324\r\n+QFLST: \"UFS:pw.pem\",512"+ok;
static const string withFile="+QFLST: \"UFS:pv1a2b3c4d.wav\",16384\r\n"+inventory;
static const string list="AT+QFLST=\"UFS:*\"", del="AT+QFDEL=\"UFS:pv1a2b3c4d.wav\"";
static const string readStatus="AT+QAUDRD?", stop="AT+QAUDRD=0";
static const char arm[]="ARM 1a2b3c4d", done[]="DONE 1a2b3c4d";
static string logText() {return Serial.log.str();}
static bool event(const char *s){return logText().find(string("PW VOICE ")+s+"\n")!=string::npos;}
struct Rig {
    Marker m={};
    Voice v;
    Rig():v(m) {
        Serial.log.str("");
        assert(cell.done());
    }
    ~Rig() {
        assert(cell.done());
        assert(logText().find(".wav")==string::npos);
        assert(logText().find("unrelated")==string::npos);
    }
    void armKey(uint32_t when=100) {
        v.control(arm,when,true); assert(v.armed(when));
        assert(event("READY 1a2b3c4d"));
    }
    void prepare() {
        armKey(); v.hold(500,true);
        cell.at(readStatus,idle); v.poll(500,true);
        cell.at(list,inventory); v.poll(501,true);
    }
    void listen() {
        prepare();
        cell.at("AT+QAUDRD=1,\"pv1a2b3c4d.wav\",13,0"); v.poll(502,true);
        cell.at(readStatus,busy); v.poll(503,true); assert(!v.listening());
        v.poll(504,true);
        assert(v.listening() && event("LISTEN 1a2b3c4d") && m.magic);
    }
    void finishMic(uint32_t now=1000,bool key=false,bool transfer=true){
        cell.at(stop,"\r\n+QAUDRIND: 0,0"+ok); v.poll(now,key);
        assert(v.stopping());
        cell.at(readStatus,idle); v.poll(now+1,key);
        cell.at(list,withFile); v.poll(now+2,key);
        if(transfer) { v.poll(now+3,key); assert(event("FILE 1a2b3c4d")); }
    }
    void clean(uint32_t now=1300){
        cell.at(del); v.poll(now,false);
        cell.at(list,inventory); v.poll(now+1,false); v.poll(now+2,false);
        assert(!v.active() && !m.magic);
    }
};
static void keys() {
    Button b;
    auto key=[&](int level,uint32_t now,bool armed=true){return b.sample(level,armed,false,now);};
    assert(key(1,1)==NONE && key(1,4201)==NONE); // held during boot
    assert(key(0,4300)==NONE && key(0,4340)==NONE && b.ready);
    assert(key(1,4410)==NONE && key(0,4440)==NONE && key(0,4500)==NONE); // bounce
    assert(key(1,4600)==NONE && key(1,4640)==NONE && key(0,4720)==NONE && key(0,4760)==SHORT);
    assert(key(1,4800)==NONE && key(1,4840)==NONE && key(1,5189)==NONE);
    assert(key(1,5190)==TALK && key(1,9320)==NONE && key(0,9324)==NONE && key(0,9366)==RELEASE);
    assert(key(1,9400,false)==NONE && key(1,9440,false)==NONE && key(1,10800)==NONE);
    assert(key(0,10810)==NONE && key(0,10850)==PAGE); // pairing mid-press cannot capture
    assert(key(1,11000,false)==NONE && key(1,11040,false)==NONE);
    assert(key(0,15100,false)==NONE && key(0,15140,false)==DEMO);
}
int main(){
    keys();
    {
        Rig x;
        for(auto s:{"ARM 1A2B3C4D","ARM test","ARM 12345678 ","ARM 1a2b3c4d\r","KEY","LISTEN","DONE 1a2b3c4d","OK"})
            x.v.control(s,15,true);
        assert(!x.v.armed(20)); x.v.hold(24,true); x.v.poll(30,true);
        x.armKey(); x.v.poll(120,true); x.v.poll(130,false); assert(!x.v.active());
        x.v.hold(3600,true); assert(!x.v.active()); // expired
    }
    {
        Rig x; x.armKey(); x.v.hold(500,false);
        assert(!x.v.active() && event("ERROR 1a2b3c4d BUSY"));
    }
    {
        Rig x; x.armKey(); x.v.hold(500,true);
        cell.at(readStatus,busy); x.v.poll(500,true); x.v.poll(510,true);
        assert(!x.v.active() && event("ERROR 1a2b3c4d BUSY"));
    }
    for(const auto &inv:{withFile,string("+QFLST: \"UFS:PV1A2B3C4D.WAV\",123\r\n")+inventory,
                         string("+QFLST: malformed")+ok,ok,string("ERROR\r\n")}) {
        Rig x; x.armKey(); x.v.hold(500,true);
        cell.at(readStatus,idle); x.v.poll(500,true);
        cell.at(list,inv); x.v.poll(501,true); x.v.poll(502,true);
        assert(!x.v.active() && !x.m.magic && logText().find("ERROR")!=string::npos);
    }
    {
        Rig x; x.prepare(); x.v.poll(503,false);
        assert(!x.v.active() && !x.m.magic && event("ERROR 1a2b3c4d SHORT"));
    }
    {
        // Even a race after a successful preflight must not delete an existing file.
        Rig x; x.prepare();
        cell.at(R"(AT+QAUDRD=1,"pv1a2b3c4d.wav",13,0)","+QAUDRIND: 0,1"+ok);
        x.v.poll(502,true);
        cell.at(stop); x.v.poll(503,true);
        cell.at(readStatus,idle); x.v.poll(504,true); x.v.poll(505,true);
        assert(!x.v.active() && !x.m.magic && event("ERROR 1a2b3c4d EXISTS"));
    }
    {
        Rig x; x.listen(); x.v.release(); x.finishMic(1000,true);
        x.v.control("DONE 00000000",1200,true); x.v.poll(1200,false);
        x.v.control(done,1220,true); cell.at(list,withFile); x.v.poll(1220,false);
        x.clean(); assert(event("CLEAN 1a2b3c4d"));
        x.v.control("OK",1400,true); assert(x.v.feedback(1500)==SUCCESS);
        x.v.control(arm,1510,true); assert(!x.v.armed(1511));
        x.v.control("ARM 33333333",1520,true); assert(x.v.armed(1521));
        x.v.control(arm,1530,true); assert(event("ERROR 1a2b3c4d USED"));
    }
    {
        Rig x; x.listen(); x.v.control(arm,3600,true); // late renewal is not accepted
        x.finishMic(3600,true,false); x.clean(3620);
        assert(event("ERROR 1a2b3c4d LINK") && !event("FILE 1a2b3c4d"));
    }
    {
        Rig x; x.listen();
        for(unsigned i=1000;i<=10000;i+=1000) {x.v.control(arm,i,false); x.v.poll(i,true);}
        x.v.poll(10501,true); assert(x.v.listening());
        x.finishMic(10502,true);
        x.v.poll(30504,false); assert(x.v.active());
        cell.at(list,withFile); x.v.poll(30505,false); x.clean(30506);
        assert(event("ERROR 1a2b3c4d TIMEOUT") && !event("CLEAN 1a2b3c4d"));
    }
    {
        Rig x; x.listen(); cell.at(stop); x.v.poll(800,false);
        cell.at(readStatus,busy); x.v.poll(801,false); x.v.poll(802,false);
        assert(x.v.trouble() && event("ERROR 1a2b3c4d STOP"));
        x.v.poll(1301,false); cell.at(stop); x.v.poll(1302,false);
        cell.at(readStatus,idle); x.v.poll(1303,false);
        cell.at(list,withFile); x.v.poll(1304,false);
        x.clean(1310); assert(!event("FILE 1a2b3c4d"));
    }
    {
        // An interrupted start can leave a terminal reply one command behind.
        // The old idle line must not confirm STOP or mask a subsequent busy.
        Rig x; x.listen();
        cell.at(stop); x.v.poll(800,false);
        cell.at(readStatus,"ERROR\r\n"+idle); x.v.poll(801,false); x.v.poll(802,false);
        assert(x.v.trouble() && cell.available());
        x.v.poll(850,false);
        assert(x.v.stopping() && !cell.available());
        cell.at(stop); x.v.poll(1302,false);
        cell.at(readStatus,busy); x.v.poll(1303,false); x.v.poll(1304,false);
        assert(x.v.trouble() && x.v.stopping());
        cell.at(stop); x.v.poll(1804,false);
        cell.at(readStatus,idle); x.v.poll(1805,false);
        cell.at(list,withFile); x.v.poll(1806,false); x.clean(1810);
        assert(!event("FILE 1a2b3c4d") && !event("CLEAN 1a2b3c4d"));
    }
    {
        Rig x; x.listen(); x.finishMic(); x.v.control(done,1200,true);
        cell.at(list,withFile); x.v.poll(1201,false);
        cell.at(del,"ERROR\r\n"); x.v.poll(1202,false);
        cell.at(list,withFile); x.v.poll(1203,false); x.v.poll(1204,false);
        assert(x.v.trouble() && event("ERROR 1a2b3c4d CLEANUP"));
        cell.at(list,withFile); x.v.poll(2704,false); x.clean(2705);
        assert(!event("CLEAN 1a2b3c4d"));
    }
    {
        Rig x; x.listen(); Voice recovered(x.m); recovered.recover(0);
        cell.at(stop); recovered.poll(1,false);
        cell.at(readStatus,idle); recovered.poll(2,false);
        cell.at(list,withFile); recovered.poll(3,false);
        cell.at(del); recovered.poll(4,false);
        cell.at(list,inventory); recovered.poll(5,false); recovered.poll(6,false);
        assert(!x.m.magic && event("ERROR 1a2b3c4d RESET") && !event("FILE 1a2b3c4d"));
    }
    puts("voice button, ownership, stop, handoff, heartbeat, timeout, retry, reset tests passed");
}
