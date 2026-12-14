#include "../pocket/notify.h"
#include <cassert>
#include <string>
int main(){
    pwwx::Notifier wx;
    int sent=0, code=200;
    std::string payload;
    auto submit=[&](const char *body){
        ++sent;payload=body;
        return code==0 ? pwwx::Outcome("UNKNOWN") : pwwx::Outcome(code==200?"ACCEPTED":"REJECTED",code);
    };
    const char *alias="demo_only_test_token";
    assert(!wx.enable() && !wx.startTest() && !wx.bind("short"));
    assert(!wx.startChange(false,true,true,false));
    wx.submit(-1,nullptr,nullptr,submit);
    assert(sent==0 && wx.bind(alias) && !wx.bind(alias));
    assert(!wx.enable() && !wx.startChange(false,true,true,false));
    assert(wx.startTest() && !wx.startTest() && !wx.clear() && !wx.enable());
    code=0;wx.submit(-1,nullptr,nullptr,submit);
    assert(sent==1 && !wx.enable() && !strcmp(wx.state(),"READY"));
    code=200;assert(wx.startTest());
    wx.submit(-1,nullptr,nullptr,submit);
    assert(sent==2 && !strcmp(wx.state(),"WAIT") && payload.find("测试消息")!=std::string::npos);
    assert(!wx.startChange(false,true,true,false) && wx.enable() && !wx.startTest());
    assert(!wx.startChange(true,true,true,false)); // initial baseline
    assert(!wx.startChange(false,false,true,false)); // unchanged
    assert(!wx.startChange(false,true,false,false)); // journal error
    assert(!wx.startChange(false,true,true,true)); // demo
    assert(wx.startChange(false,true,true,false));
    assert(!wx.startChange(false,true,true,false));
    wx.submit(1,"v1","v2",submit);
    wx.submit(1,"v1","v2",submit);
    assert(sent==3 && payload.find("v1")!=std::string::npos && payload.find("v2")!=std::string::npos);
    assert(wx.disable() && !wx.enable() && !wx.startChange(false,true,true,false));
    assert(wx.startTest());wx.submit(-1,nullptr,nullptr,submit);
    assert(wx.enable() && wx.startChange(false,true,true,false));
    code=900;wx.submit(0,"none","major",submit);
    assert(!wx.startChange(false,true,true,false) && !wx.startTest() && !wx.enable());
    assert(wx.clear() && !strcmp(wx.state(),"OFF") && !wx.startTest());
    assert(sent==5);
}
