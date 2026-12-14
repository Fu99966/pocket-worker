#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

// B1 and the pressure pad share the same recorder. Only
// poll() issues AT commands, and only worker::run() calls it. No raw modem
// responses, audio or recognised text are echoed to the debug console.
namespace pwvoice {
enum ButtonEvent { NONE, SHORT, PAGE, DEMO, TALK, RELEASE };
struct Button {
    bool raw=false, down=false, ready=false, voice=false, captured=false;
    uint32_t changed=0, pressed=0;
    ButtonEvent sample(bool level, bool armed, bool occupied, uint32_t now) {
        if(level!=raw) { raw=level; changed=now; }
        // Require a stable release after boot. Never capture a pre-held button.
        if(!ready) {
            if(!level && now-changed>=35) ready=true;
            return NONE;
        }
        if(down!=raw && now-changed>=35) {
            down=raw;
            if(down) {
                pressed=now; captured=occupied; voice=armed && !occupied;
            } else {
                const uint32_t elapsed=now-pressed;
                const bool consumed=captured || (voice && elapsed>=350);
                captured=voice=false;
                if(consumed) return RELEASE;
                return elapsed>=4000?DEMO:elapsed>=1300?PAGE:SHORT;
            }
        }
        if(voice && raw && down && !captured && now-pressed>=350) {
            captured=true;
            return TALK;
        }
        return NONE;
    }
};

// Pressure::held already includes median filtering, hysteresis and debounce.
// A host connecting, renewing a stale lease or changing mode during a press
// must never promote that existing pressure to a new recording.
class PadGesture {
    uint32_t pressed=0, released=0, stableAt=0;
    bool down=false, first=false, waitRelease=true, consumed=false;
    bool pressedInRoom=false, changed=false, stable=false, switching=false;
public:
    enum Event { NONE, DOUBLE, TALK_NOTE, TALK_ROOM };
    bool pending() const { return first || down || switching || consumed; }
    bool waitingSecond() const { return first; }
    bool preparing(uint32_t now) const { return down && stable && now-stableAt>=170; }
    bool targetRoom() const { return pressedInRoom; }
    void reset() { consumed=switching=first=down=false; waitRelease=true; }
    // A web toggle invalidates tap pairs but never reroutes a note already
    // being held. Only loss of ARM or MODE freshness cancels the whole press.
    void modeChanged() { switching=first=false; changed=true; }
    Event sample(uint32_t now, bool held, bool available, bool firm, bool room, bool contact) {
        if(!available || waitRelease) {
            consumed=switching=first=down=false;
            waitRelease=held || contact || firm || !available;
            return NONE;
        }
        // The whole second press belongs to DOUBLE, even if the new MODE
        // arrives immediately. Only a debounced lift can free this contact.
        if(!contact) consumed=false;
        // A second tap is a request, not confirmation. Do not count any
        // recording time in the old mode. Without confirmation require a
        // release before accepting a new gesture.
        if(switching) {
            if(now-released>=1500) reset();
            return NONE;
        }
        if(consumed) return NONE;
        if(contact) {
            if(!down) {
                // A 10 ms sample gate and edge jitter round the physical
                // 40..700 ms interval. Both edges have passed debounce.
                const uint32_t gap=now-released;
                if(first && gap>=30 && gap<=720) {
                    first=false;
                    consumed=switching=true;
                    released=now;
                    return DOUBLE;
                }
                first=false;
                down=true;
                pressed=now;
                pressedInRoom=room;
                changed=stable=false;
            }
            if(!held) { stable=false; return NONE; }
            if(!stable) { stable=true; stableAt=now; }
            // The release filter lags the physical edge. Never open a mic
            // during that tail, even if the hold threshold just elapsed.
            if(now-stableAt<350 || !firm) return NONE;
            reset();
            return pressedInRoom?TALK_ROOM:TALK_NOTE;
        }
        if(!down) {
            if(first && now-released>720) first=false;
            return NONE;
        }
        down=false;
        const uint32_t length=now-pressed;
        // Contact precedes stable pressure. If no TALK actually started,
        // a 350..450 ms physical touch can still be the first tap.
        first=!changed && length>=30 && length<=450;
        released=now;
        return NONE;
    }
};

// The linker's existing NOLOAD section can survive a warm white-board reset.
// Never discover files to delete by wildcards. These words identify the one
// in-flight file. A cold start with no valid marker owns nothing.
struct Marker { uint32_t magic, id, inverse, stage; };
enum Phase { IDLE, IDLE_CHECK, PREFLIGHT, STARTING, START_CHECK, LISTENING, STOPPING,
             STOP_CHECK, STOP_RETRY, FILE_CHECK, READING, CLEAN_CHECK,
             DELETING, VERIFY_DELETE, CLEAN_RETRY };
enum Notice { CLEAR, PROCESSING, SUCCESS, FAILURE };
class Voice {
    static constexpr uint32_t MAGIC=0x50565731;
    static constexpr uint32_t IN_MIC=0x1ee71422, IN_FILE=0x50f3bc15;
    volatile Marker &marker;
    char token[9]={}, name[24]={}, line[240]={};
    // Three bit tests per 32-bit nonce. No false negatives within this boot.
    // A collision rejects the nonce and asks the Mac for a fresh one.
    uint8_t spent[16384]={};
    uint32_t nonce=0, lease=0, started=0, phaseAt=0, noticeAt=0;
    bool paired=false, released=false, complete=false, reported=false;
    PadGesture pad;
    uint32_t modeAt=0, switchedAt=0;
    bool modeSeen=false, room=false, padSource=false, capturedRoom=false;
    bool needsCheck=false, startedOK=false, protect=false;
    bool malformed=false, seenStatus=false, stopped=false, listed=false, present=false, readable=false;
    size_t pos=0;
    const char *error=nullptr;
    Phase phase=IDLE;
    Notice note=CLEAR;

    static bool parse(const char *s, uint32_t &n) {
        if(strlen(s)!=8) return false;
        n=0;
        for(; *s; ++s) {
            if(*s>='0' && *s<='9') n=n*16+(*s-'0');
            else if(*s>='a' && *s<='f') n=n*16+(*s-'a'+10);
            else return false;
        }
        return true;
    }
    bool used(uint32_t x, bool mark=false) {
        bool hit=true;
        for(int k=0;k<3;++k) {
            x=x*0x9e3779b1u+0x5d588b65u;
            x^=x>>16;
            const uint32_t i=x>>15;
            uint8_t &b=spent[i/8], mask=uint8_t(1u<<(i&7));
            if(!(b&mask)) hit=false;
            if(mark) b|=mask;
        }
        return hit;
    }
    void emit(const char *event, const char *reason=nullptr) const {
        char text[72];
        snprintf(text,sizeof text,"PW VOICE %s %s%s%s",event,token,reason?" ":"",reason?reason:"");
        Serial.println(text);
    }
    void notice(Notice n, uint32_t now) { note=n; noticeAt=now; }
    void remember() {
        marker.id=nonce; marker.inverse=~nonce;
        marker.stage=IN_MIC; marker.magic=MAGIC;
    }
    void change(Phase p, uint32_t now) {
        phase=p; phaseAt=now; pos=0;
        malformed=seenStatus=stopped=listed=present=readable=false;
    }
    void fail(const char *reason, uint32_t now) {
        if(!reported) emit("ERROR",reason);
        reported=true; error=reason; notice(FAILURE,now);
    }
    void finish(uint32_t now) {
        marker.magic=0;
        if(error) fail(error,now);
        else { emit("CLEAN"); notice(PROCESSING,now); }
        paired=false;
        change(IDLE,now);
    }
    void send(Phase p,const char *at,uint32_t now) {
        change(p,now); cell.print(at); cell.write('\r');
    }
    void files(Phase p,uint32_t now) { send(p,"AT+QFLST=\"UFS:*\"",now); }
    void stop(uint32_t now) { send(STOPPING,"AT+QAUDRD=0",now); }
    void cleanupFailed(uint32_t now) {
        fail("CLEANUP",now); change(CLEAN_RETRY,now);
    }
    void stopFailed(uint32_t now) {
        fail("STOP",now); change(STOP_RETRY,now);
    }
    void inspect(const char *p) {
        if(!strncmp(p,"+QAUDRD:",8)) {
            p+=8; while(*p==' ') ++p;
            if(seenStatus || (strcmp(p,"0") && strcmp(p,"1"))) malformed=true;
            seenStatus=true; stopped=!strcmp(p,"0");
        } else if(!strncmp(p,"+QFLST:",7)) {
            p+=7; while(*p==' ') ++p;
            const char *end=strrchr(p,'"');
            if(strncasecmp(p,"\"UFS:",5) || !end || end<=p+5 || end[1]!=',') {
                malformed=true; return;
            }
            listed=true;
            if(size_t(end-p-1)==strlen(name) && !strncasecmp(p+1,name,strlen(name))) {
                present=true;
                char *last=nullptr;
                unsigned long bytes=strtoul(end+2,&last,10);
                readable=last!=end+2 && !*last && bytes>44;
            }
        } else if(!strncmp(p,"+QAUDRIND:",10)) {
            int state=-1, code=-1;
            if(sscanf(p+10," %d , %d",&state,&code)!=2 || state!=0) {
                malformed=true;
                return;
            }
            // EC200U can use 0,1 both for an unknown error and for an
            // existing file. If ownership was never established, do not delete.
            if(!startedOK && code==1) { protect=true; error="EXISTS"; }
            else if(code || phase==LISTENING || phase==STARTING || phase==START_CHECK)
                error="AUDIO";
        }
    }
public:
    explicit Voice(volatile Marker &m):marker(m){}
    void recover(uint32_t now) {
        if(marker.magic!=MAGIC || marker.id!=~marker.inverse ||
           (marker.stage!=IN_MIC && marker.stage!=IN_FILE)) return;
        nonce=marker.id; used(nonce,true);
        snprintf(token,sizeof token,"%08lx",(unsigned long)nonce);
        snprintf(name,sizeof name,"UFS:pv%s.wav",token);
        error="RESET"; released=true;
        // After FILE the computer may still be reading. Respect its full window.
        if(marker.stage==IN_FILE) change(READING,now);
        else { change(STOP_RETRY,now); phaseAt=now-500; }
    }
    bool active() const { return phase!=IDLE; }
    bool listening() const { return phase==LISTENING; }
    bool fromPad() const { return padSource; }
    bool roomMode() const { return room; }
    bool recordingRoom() const { return capturedRoom; }
    bool padOnline(uint32_t now) const { return modeSeen && now-modeAt<3500; }
    bool showMode(uint32_t now) const { return padOnline(now) && now-switchedAt<1800; }
    bool padPending() const { return pad.pending(); }
    bool padFirst() const { return pad.waitingSecond(); }
    bool padPreparing(uint32_t now) const { return pad.preparing(now); }
    bool padTargetRoom() const { return pad.targetRoom(); }
    uint32_t limit() const { return padSource?60000u:10000u; }
    uint32_t remaining(uint32_t now) const {
        const uint32_t elapsed=now-started;
        return listening() && elapsed<limit() ? limit()-elapsed : 0;
    }
    bool stopping() const { return phase==STOPPING || phase==STOP_CHECK || phase==STOP_RETRY; }
    bool preparing() const { return phase==IDLE_CHECK || phase==PREFLIGHT || phase==STARTING || phase==START_CHECK; }
    bool trouble() const { return reported && active(); }
    bool armed(uint32_t now) const { return paired && !active() && now-lease<3500; }
    Notice feedback(uint32_t now) const {
        return now-noticeAt<(note==PROCESSING?20000u:2800u)?note:CLEAR;
    }
    // Only input from the local USB console. No verb can initiate a recording.
    void control(const char *s, uint32_t now, bool available) {
        uint32_t id;
        if(!strcmp(s,"MODE NOTE") || !strcmp(s,"MODE ROOM")) {
            const bool nextRoom=!strcmp(s,"MODE ROOM");
            if(!padOnline(now) || room!=nextRoom) {
                if(!padOnline(now)) pad.reset();
                else pad.modeChanged();
                switchedAt=now;
            }
            if(!active() && room!=nextRoom && note!=PROCESSING) notice(CLEAR,now);
            modeSeen=true;
            modeAt=now;
            room=nextRoom;
        } else if(!strncmp(s,"ARM ",4) && parse(s+4,id)) {
            if(active()) {
                // An expired lease cannot be revived while the microphone is active.
                if(id==nonce && now-lease<3500) lease=now;
                else if(id!=nonce && phase!=READING) paired=false;
                return;
            }
            if(used(id)) {
                if(id!=nonce) { char out[48]; snprintf(out,sizeof out,"PW VOICE ERROR %s USED",s+4); Serial.println(out); }
                return;
            }
            if(!available) {
                if(paired && id==nonce && now-lease<3500) lease=now;
                return;
            }
            if(id!=nonce || !armed(now)) pad.reset();
            strcpy(token,s+4); nonce=id; lease=now; paired=true;
            emit("READY");
        } else if(!strncmp(s,"DONE ",5) && parse(s+5,id) && phase==READING &&
                  id==nonce && now-phaseAt<20000) complete=true;
        else if(!active() && feedback(now)==PROCESSING) {
            if(!strcmp(s,"OK")) notice(SUCCESS,now);
            else if(!strcmp(s,"FAIL")) notice(FAILURE,now);
        }
    }
    void release() { released=true; }
    void hold(uint32_t now, bool available, PadGesture::Event origin=PadGesture::NONE) {
        if(active()) return;
        capturedRoom=origin==PadGesture::TALK_ROOM;
        padSource=capturedRoom || origin==PadGesture::TALK_NOTE;
        if(!armed(now)) { notice(FAILURE,now); return; }
        used(nonce,true);
        released=complete=reported=startedOK=protect=false;
        error=nullptr;
        if(!available) { fail("BUSY",now); paired=false; return; }
        snprintf(name,sizeof name,"UFS:pv%s.wav",token);
        change(IDLE_CHECK,now);
        needsCheck=true;
    }
    // Called only by the physical ADC sampler. A tap never enters hold().
    void samplePad(uint32_t now, bool held, bool available, bool firm, bool contact) {
        if(active() && padSource && !held) release();
        const bool ready=available && padOnline(now) && armed(now);
        const auto event=pad.sample(now,held,ready,firm,room,contact);
        switch(event) {
            case PadGesture::TALK_ROOM:
            case PadGesture::TALK_NOTE: hold(now,true,event); break;
            case PadGesture::DOUBLE: emit("DOUBLE"); break;
            default: break;
        }
    }
    // Nonblocking ownership of the inter-board UART. No dispatch from uiTick().
    // pressed must include the actual GPIO sample, never a simulated USB key.
    void poll(uint32_t now, bool pressed) {
        if(!padOnline(now)) modeSeen=false;
        if(!active()) {
            if(now-lease>=3500) paired=false;
            return;
        }
        if(phase==READING) {
            if(complete || now-phaseAt>=20000) {
                if(!complete) error="TIMEOUT";
                files(CLEAN_CHECK,now);
            }
            return;
        }
        // A release during STARTING can leave one extra terminal reply on
        // the UART. Consume it during the backoff, without treating it as a
        // fresh STOP_CHECK. Still inspect indications for file ownership.
        const bool drainStop=phase==STOP_RETRY;
        if(phase==CLEAN_RETRY) { if(now-phaseAt>=1500) files(CLEAN_CHECK,now); return; }
        if(preparing() || listening() || phase==STOPPING || phase==STOP_CHECK || phase==FILE_CHECK) {
            if(!paired || now-lease>=3500) { paired=false; if(!error) error="LINK"; }
            if(phase==STARTING || phase==START_CHECK || listening()) {
                if(released || !pressed || now-started>=limit() || error) {
                    if(!listening() && !error) error="SHORT";
                    stop(now); return;
                }
            }
        }
        if(phase==IDLE_CHECK && needsCheck) {
            needsCheck=false;
            if(error || released || !pressed) { if(!error) error="SHORT"; finish(now); return; }
            // Drain only bytes already buffered, never wait for new input.
            int n=cell.available();
            while(n-->0) cell.read();
            send(IDLE_CHECK,"AT+QAUDRD?",now);
            return;
        }
        // One complete modem reply at a time. No blocking read, even on a dead modem.
        bool ok=false, terminal=false;
        for(int n=0;n<512 && cell.available();++n) {
            int c=cell.read();
            if(c<0 || c=='\r') continue;
            if(c!='\n') {
                if(!c || pos+1>=sizeof line) malformed=true;
                else line[pos++]=char(c);
                continue;
            }
            line[pos]=0; pos=0;
            if(!*line) continue;
            ok=!strcmp(line,"OK");
            terminal=ok || !strcmp(line,"ERROR") || !strncmp(line,"+CME ERROR:",11);
            if(terminal && !drainStop) break;
            if(!terminal) inspect(line);
        }
        if(drainStop) {
            if(now-phaseAt>=500) stop(now);
            return;
        }
        if(listening()) {
            if(error || malformed || (terminal && !ok)) { error="AUDIO"; stop(now); }
            return;
        }
        const bool timedOut=now-phaseAt>=(phase==STOPPING?600u:1300u);
        if(!terminal && !timedOut) return;
        ok=terminal && ok && !malformed;
        switch(phase) {
        case IDLE_CHECK:
        case PREFLIGHT:
            if(!ok || error || released || !pressed) {
                if(!error) error=!ok?"MODEM":"SHORT";
                finish(now); return;
            }
            if(phase==IDLE_CHECK) {
                if(!seenStatus || !stopped) { error="BUSY"; finish(now); return; }
                files(PREFLIGHT,now);
            } else {
                // Never treat a stray OK or malformed inventory as absence.
                if(!listed || present) { error=present?"EXISTS":"INVENTORY"; finish(now); return; }
                char cmd[64]; snprintf(cmd,sizeof cmd,"AT+QAUDRD=1,\"pv%s.wav\",13,0",token);
                remember(); started=now;
                send(STARTING,cmd,now);
            }
            break;
        case STARTING:
            if(!ok || error) { if(!error) error="START"; stop(now); return; }
            send(START_CHECK,"AT+QAUDRD?",now);
            break;
        case START_CHECK:
            if(!ok || !seenStatus || stopped || error) {
                if(!error) error="START";
                stop(now); return;
            }
            startedOK=true;
            change(LISTENING,now);
            emit("LISTEN",capturedRoom?"PAD_ROOM":padSource?"PAD_NOTE":nullptr);
            break;
        case STOPPING:
            send(STOP_CHECK,"AT+QAUDRD?",now);
            break;
        case STOP_CHECK:
            if(!ok || !seenStatus || !stopped) { stopFailed(now); return; }
            if(protect) { finish(now); return; }
            marker.stage=IN_FILE;
            files(error?CLEAN_CHECK:FILE_CHECK,now);
            break;
        case FILE_CHECK:
            if(ok && listed && readable && !error) { change(READING,now); emit("FILE"); return; }
            if(!error) error="AUDIO";
            files(CLEAN_CHECK,now);
            break;
        case CLEAN_CHECK:
        case VERIFY_DELETE:
            if(!ok || !listed) { cleanupFailed(now); return; }
            if(!present) { finish(now); return; }
            if(phase==VERIFY_DELETE) { cleanupFailed(now); return; }
            {
                char cmd[52]; snprintf(cmd,sizeof cmd,"AT+QFDEL=\"%s\"",name);
                send(DELETING,cmd,now);
            }
            break;
        case DELETING:
            files(VERIFY_DELETE,now);
            break;
        default: break;
        }
    }
};
} // namespace pwvoice
