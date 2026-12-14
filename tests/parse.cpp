#include "../pocket/pwparse.h"
#include <cassert>
#include <cstdio>
int main() {
    char text[40]{};
    uint64_t id=0;
    const char* states[]={"none","minor","major","critical","maintenance"};
    for (auto state:states) {
        char s[140];
        snprintf(s,sizeof(s),R"({"fake":{"indicator":"critical"},"status":{"indicator":"%s"}})",state);
        assert(pwStatus(s,text,sizeof(text)) && !strcmp(text,state));
    }
    assert(pwStatus(R"({"st\u0061tus" : {"indicator": "no\u006ee"}})",text,5) && !strcmp(text,"none"));
    const char* bad[] = {
        R"({"status":{"indicator":"unknown"}})",
        R"({"status":{"sub":{"indicator":"minor"}}})",
        R"({"status":{"indicator":"none","indicator":"minor"}})",
        R"({"status":{"indicator":"none"}}oops)",
        R"({"status":{"indicator":"none"},"status":{}})",
        R"({"status":{"indicator":"none\u0000"}})"
    };
    for(auto s:bad) assert(!pwStatus(s,text,sizeof(text)));
    auto json=R"({"tag_nameX":"fake","body":"\"id\":23, } ] \\ \u7231","assets":[{"id":1,"tag_name":"bad"},true,null,false,-0.2E+2],"tag_name":"v2.34.2","id":322757947})";
    assert(pwRelease(json,text,8,id) && id==322757947 && !strcmp(text,"v2.34.2"));
    assert(!pwRelease(json,text,7,id));
    for (size_t i=0;i<strlen(json);i++) {
        char s[300]={};
        memcpy(s,json,i);
        assert(!pwRelease(s,text,sizeof(text),id));
    }
    const char* broken[]={
        R"({"tag_name":"v1","id":18446744073709551616})",
        R"({"tag_name":"v1","id":-1})",
        R"({"tag_name":"v1","id":1.1})",
        R"({"tag_name":"v1","author":{"id":1}})",
        R"({"tag_name":"v1","id":01})",
        R"({"tag_name":"v1","id":1,"id":2})",
        R"({"tag_name":"v1","id":1,})",
        R"({"tag_name":"v1\n","id":1})",
        R"({"tag_name":"v1\u007f","id":1})",
        R"({"tag_name":"v1中文","id":1})",
        R"({"tag_name":"","id":1})",
        R"({"tag_name":"v1","id":1,"d":[[[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]]]]]})"
    };
    for(auto s:broken) assert(!pwRelease(s,text,sizeof(text),id));
    assert(!pwRelease(nullptr,text,sizeof(text),id));
    assert(!pwRelease(json,nullptr,sizeof(text),id));
    assert(!pwStatus("",text,0));
    assert(pwRelease(R"({"id":18446744073709551615,"tag_name":"v\u0031\/a"})",text,sizeof(text),id));
    assert(id==UINT64_MAX && !strcmp(text,"v1/a"));
    puts("PASS pwStatus / pwRelease");
}
