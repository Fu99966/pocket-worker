#pragma once
#include <Arduino.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "certs.h"

// The application owns cell (115200 baud). uiTick must never issue AT commands.
namespace pwnet {
static char line[240];
static char result[240];

inline int byteUntil(uint32_t start, uint32_t ms) {
    static uint32_t lastTick;
    while (millis()-start < ms) {
        if (millis()-lastTick >= 10) { lastTick=millis(); uiTick(); }
        int v=cell.read();
        if (v>=0) return v;
        delay(1);
    }
    return -1;
}
inline bool next(uint32_t t, uint32_t ms) {
    size_t n=0;
    for (;;) {
        int c=byteUntil(t,ms);
        if(c<0) return false;
        if(c=='\n') {
            if(!n) continue;
            line[n]=0;
            if(!strcmp(line,"ERROR") || !strncmp(line,"+CME ERROR:",11)) {
                Serial.print("PW AT ERROR ");
                Serial.println(line[0]=='+' ? atoi(line+11) : -1);
                return false;
            }
            return true;
        }
        if(c!='\r' && n+1<sizeof(line)) line[n++]=(char)c;
    }
}
inline void send(const char *s) { cell.print(s); cell.write('\r'); }
inline bool waitFor(const char *end, uint32_t ms, const char *capture=nullptr) {
    uint32_t t=millis();
    result[0]=0;
    while(next(t,ms)) {
        if(capture && !strncmp(line,capture,strlen(capture))) strcpy(result,line);
        if(!strcmp(line,end)) return !capture || result[0];
    }
    return false;
}
inline bool cmd(const char *s, const char *capture=nullptr, uint32_t ms=3000) {
    send(s);
    return waitFor("OK",ms,capture);
}
inline bool urc(const char *prefix,uint32_t ms) {
    uint32_t t=millis();
    while(next(t,ms)) if(!strncmp(line,prefix,strlen(prefix))) return true;
    return false;
}
inline bool clockRead(int &h,int &m,int &s) {
    if(!cmd("AT+CCLK?","+CCLK:",1600)) return false;
    int y,mo,d,tz;
    if(sscanf(result,"+CCLK: \"%d/%d/%d,%d:%d:%d%d",&y,&mo,&d,&h,&m,&s,&tz)!=7 ||
       y<24 || mo<1 || mo>12 || d<1 || d>31 || h<0 || h>23 || m<0 || m>59 ||
       s<0 || s>59 || tz < -48 || tz>56) return false;
    int x=(h*60+m+480-15*tz+1440)%1440;
    h=x/60; m=x%60;
    return true;
}
inline const char *connectData() {
    Serial.println("PW AT");
    while(cell.available()) cell.read();
    if(!cmd("AT",nullptr,1200) && !cmd("AT",nullptr,1800)) return "NO MODEM";
    if(!cmd("ATE0")) return "MODEM ERR";
    if(!cmd("AT+CPIN?","+CPIN:") || !strstr(result,": READY")) return "NO SIM";
    int mode=0,reg=0;
    if(!cmd("AT+CEREG?","+CEREG:") ||
       sscanf(result,"+CEREG: %d,%d",&mode,&reg)!=2 || (reg!=1 && reg!=5)) return "NO LTE";
    Serial.println("PW LTE");
    if(!cmd("AT+QIACT?","+QIACT: 1,1,")) {
        if(!cmd("AT+QIACT=1",nullptr,151000) ||
           !cmd("AT+QIACT?","+QIACT: 1,1,")) return "NO DATA";
    }
    int h,m,s;
    if(!clockRead(h,m,s)) return "NO CLOCK";
    return nullptr;
}
inline bool trust(const char *name,const char *pem) {
    char at[112], key[70];
    const size_t count=strlen(pem);
    snprintf(key,sizeof key,"+QFLST: \"%s\"",name);
    send("AT+QFLST=\"UFS:*\"");
    uint32_t t=millis();
    bool exists=false;
    for(;;) {
        if(!next(t,10000)) return false;
        if(!strcmp(line,"OK")) break;
        if(!strncmp(line,key,strlen(key))) {
            if(strtoul(line+strlen(key)+1,nullptr,10)!=count) return false;
            exists=true;
        }
    }
    if(!exists) {
        Serial.println("PW NEW CA");
        snprintf(at,sizeof at,"AT+QFUPL=\"%s\",%u,30",name,(unsigned)count);
        send(at);
        if(!waitFor("CONNECT",5000)) return false;
        cell.write((const uint8_t*)pem,count);
        if(!waitFor("OK",32000,"+QFUPL:")) return false;
    }
    snprintf(at,sizeof at,"AT+QFDWL=\"%s\"",name);
    send(at);
    if(!waitFor("CONNECT",5000)) return false;
    bool same=true;
    t=millis();
    for(size_t i=0;i<count;i++) {
        int x=byteUntil(t,10000);
        if(x<0) return false;
        if(x!=(unsigned char)pem[i]) same=false;
    }
    return waitFor("OK",6000,"+QFDWL:") && same;
}
inline bool config(int ctx,const char *name) {
    char at[120];
    // Each operation owns the HTTP client. Clear stale custom headers and
    // previous POST content type before selecting this request's TLS profile.
    if(!cmd("AT+QHTTPCFG=\"reset\""))return false;
    const char *settings[]={
        "AT+QSSLCFG=\"sslversion\",%d,3", "AT+QSSLCFG=\"ciphersuite\",%d,0XC02F",
        "AT+QSSLCFG=\"seclevel\",%d,1", "AT+QSSLCFG=\"cacert\",%d,\"%s\"",
        "AT+QSSLCFG=\"sni\",%d,1", "AT+QSSLCFG=\"ignorelocaltime\",%d,0",
        "AT+QSSLCFG=\"ignoreinvalidcertsign\",%d,0", "AT+QSSLCFG=\"ignoremulticertchainverify\",%d,0",
        "AT+QSSLCFG=\"ignorecertitem\",%d,0", "AT+QHTTPCFG=\"sslctxid\",%d",
        "AT+QHTTPCFG=\"contextid\",1", "AT+QHTTPCFG=\"rspout/auto\",0",
        "AT+QHTTPCFG=\"responseheader\",0", "AT+QHTTPCFG=\"requestheader\",0",
        "AT+QHTTPCFG=\"header\",\"User-Agent: PocketWorker\""
    };
    unsigned i=0;
    for(auto setting: settings) {
        snprintf(at,sizeof at,setting,ctx,name);
        if(!cmd(at)) {
            Serial.print("PW CONFIG FAIL "); Serial.println(i);
            return false;
        }
        ++i;
    }
    return true;
}
inline const char *readBody(char *buf,size_t cap,int len) {
    send("AT+QHTTPREAD=30");
    if(!waitFor("CONNECT",32000)) return "READ FAIL";
    uint32_t t=millis();
    size_t n=0;
    bool bad=false;
    // No Content-Length: a raw CR LF OK CR LF sequence is invalid inside a JSON string.
    char tail[6]={};
    while(len<0 || n<(size_t)len) {
        int c=byteUntil(t,33000);
        if(c<0) return "READ TIMEOUT";
        if(!c) bad=true;
        if(n+1<cap) buf[n]=(char)c;
        n++;
        if(len<0) {
            memmove(tail,tail+1,5); tail[5]=(char)c;
            if(!memcmp(tail,"\r\nOK\r\n",6)) { n-=6;break; }
        }
    }
    if(len>=0 && !waitFor("OK",4000)) return "READ END";
    int err=-1;
    if(!urc("+QHTTPREAD:",32000) || sscanf(line,"+QHTTPREAD: %d",&err)!=1 || err)
        return "READ ERR";
    if(n>=cap) return "TOO LARGE";
    if(!n || bad) return "BAD DATA";
    buf[n]=0;
    Serial.print("PW RX "); Serial.println((unsigned)n);
    return nullptr;
}
} // pwnet

inline bool pwClock(int &hh,int &mm,int &ss) { return pwnet::clockRead(hh,mm,ss); }
inline const char* pwGet(bool release,char *buf,size_t cap) {
    using namespace pwnet;
    if(!buf || cap<2) return "NO BUFFER";
    buf[0]=0;
    const char *error=connectData();
    if(error) return error;
    const char *name=release ? "UFS:pwrelease.pem" : "UFS:pwstatus.pem";
    Serial.println(release ? "PW RELEASE CA" : "PW STATUS CA");
    if(!trust(name,release? PW_RELEASE_CA: PW_STATUS_CA)) return "CA FAIL";
    if(!config(release?2:1,name)) return "SSL CFG";
    const char *url=release ? "https://api.github.com/repos/psf/requests/releases/latest"
                            : "https://www.githubstatus.com/api/v2/status.json";
    char at[50];
    snprintf(at,sizeof at,"AT+QHTTPURL=%u,30",(unsigned)strlen(url));
    send(at);
    if(!waitFor("CONNECT",5000)) return "URL FAIL";
    cell.write((const uint8_t*)url,strlen(url));
    if(!waitFor("OK",32000)) return "URL ERR";
    Serial.println("PW HTTPS GET");
    if(!cmd("AT+QHTTPGET=60",nullptr,10000) || !urc("+QHTTPGET:",65000)) return "GET TIMEOUT";
    int err=-1,status=0,len=-1;
    int fields=sscanf(pwnet::line,"+QHTTPGET: %d,%d,%d",&err,&status,&len);
    Serial.print("PW GET ERR "); Serial.print(err); Serial.print(" HTTP "); Serial.println(status);
    if(fields<2 || err) return "HTTPS FAIL";
    if(status!=200) return "HTTP STATUS";
    return readBody(buf,cap,len);
}
