#pragma once
#include <stdint.h>
#include <string.h>
#include "pushpayload.h"

// Volatile configuration only. This type is deliberately separate from PwState
// (the persisted job baselines). No credential or remote body goes to diag().
namespace pwwx {
inline void wipe(void *dst, size_t n) {
    volatile unsigned char *p = (volatile unsigned char*)dst;
    while (n--) *p++ = 0;
}
struct Outcome {
    const char *name;
    int code;
    Outcome(const char *result, int number=0):name(result),code(number){}
};
class Notifier {
    char key[49]={};
    bool active=false, tested=false, working=false;
public:
    Outcome last=Outcome("NONE");
    const char *state() const {
        return working?"SENDING":active?"ON":tested?"WAIT":key[0]?"READY":"OFF";
    }
    bool sending() const {return working;}
    bool bind(const char *value) {
        if(key[0] || !validToken(value))return false;
        strcpy(key,value);
        return true;
    }
    bool enable(){
        if(working || active || !tested)return false;
        active=true;
        return true;
    }
    bool disable(){
        if(working || !active)return false;
        active=tested=false;
        last=Outcome("NONE");
        return true;
    }
    bool clear(){
        if(working)return false;
        wipe(key,sizeof key);
        active=tested=false;
        last=Outcome("NONE");
        return true;
    }
    bool startTest(){
        if(!key[0] || active || working || last.code==900)return false;
        tested=false; working=true;
        last=Outcome("NONE");
        return true;
    }
    bool startChange(bool first,bool changed,bool saved,bool demo){
        if(!active || working || first || !changed || !saved || demo)return false;
        working=true;
        last=Outcome("NONE");
        return true;
    }
    template<class Transport>
    void submit(int task,const char *before,const char *after,Transport send){
        if(!working)return;
        char body[512]={};
        const bool ok=(active ? task==0 || task==1 : task==-1)
                      && format(body,sizeof body,key,task,before,after);
        last=ok?send(body):Outcome("INVALID");
        wipe(body,sizeof body);
        working=false;
        // A restricted account or invalid configuration needs user action.
        if(!strcmp(last.name,"REJECTED") && (last.code==900 || last.code==903 || last.code==905))
            active=false;
        if(!active)tested=!strcmp(last.name,"ACCEPTED") && last.code==200;
    }
};
}
