#pragma once
#include "network.h"
#include "pushcert.h"
#include "notify.h"

namespace pwwx {
// Exactly one attempted submission. Never follow a redirect, fall back to
// cleartext or repeat a POST after an ambiguous modem response.
inline Outcome deliver(const char *body,char *reply,size_t cap){
    using namespace pwnet;
    const char url[]="https://www.pushplus.plus/send";
    const char name[]="UFS:pwpush.pem";
    if(connectData() || !trust(name,PW_PUSH_CA) || !config(3,name)
       || !cmd("AT+QHTTPCFG=\"contenttype\",4"))return Outcome("NETWORK");
    char at[52];
    snprintf(at,sizeof at,"AT+QHTTPURL=%u,30",(unsigned)(sizeof url-1));
    send(at);
    if(!waitFor("CONNECT",5000))return Outcome("NETWORK");
    if(cell.write((const uint8_t*)url,sizeof url-1)!=sizeof url-1 ||
       !waitFor("OK",32000))return Outcome("NETWORK");
    const size_t bytes=strlen(body);
    snprintf(at,sizeof at,"AT+QHTTPPOST=%u,30,60",(unsigned)bytes);
    send(at);
    if(!waitFor("CONNECT",127000))return Outcome("NETWORK");
    if(cell.write((const uint8_t*)body,bytes)!=bytes ||
       !waitFor("OK",32000) || !urc("+QHTTPPOST:",65000))return Outcome("UNKNOWN");
    int err=-1,status=0,len=-1;
    int count=sscanf(pwnet::line,"+QHTTPPOST: %d,%d,%d",&err,&status,&len);
    if(count<2 || err || status<100 || status>599)return Outcome("UNKNOWN");
    if(status!=200)return Outcome("HTTP",status);
    if(readBody(reply,cap,len))return Outcome("UNKNOWN");
    int code=parseCode(reply);
    if(code<0)return Outcome("INVALID");
    return Outcome(code==200?"ACCEPTED":"REJECTED",code);
}
inline Outcome post(const char *body){
    char reply[1536]={};
    Outcome out=deliver(body,reply,sizeof reply);
    wipe(reply,sizeof reply);
    wipe(pwnet::line,sizeof pwnet::line);
    wipe(pwnet::result,sizeof pwnet::result);
    return out;
}
}
