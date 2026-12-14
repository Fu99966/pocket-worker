#include "../pocket/pushpayload.h"
#include <assert.h>
#include <stdio.h>

static const char token[] = "Test_0123-abCDeF";

static void tokens() {
    assert(pwwx::validToken(token));
    assert(!pwwx::validToken(nullptr));
    assert(!pwwx::validToken(""));
    assert(!pwwx::validToken(token + 1));
    assert(!pwwx::validToken("Test_0123-abCDe!"));
    assert(!pwwx::validToken("Test_0123-abCDe\n"));
    assert(!pwwx::validToken("Test_0123-abCDe中"));
    char longToken[50];
    memset(longToken, 'a', 49);
    longToken[49] = 0;
    assert(!pwwx::validToken(longToken));
    longToken[48] = 0;
    assert(pwwx::validToken(longToken));
}

static void payloads() {
    using pwwx::format;
    char out[512];
    const char expected[] =
        R"({"token":"Test_0123-abCDeF","title":"口袋打工人","content":"这是一条测试消息。收到后，请回到值班台开启变化提醒。","channel":"clawbot","template":"txt"})";
    assert(format(out, sizeof expected, token, -1, nullptr, nullptr));
    assert(!strcmp(out, expected));
    assert(!format(nullptr, sizeof out, token, -1, "", ""));
    for (size_t n = 0; n < sizeof expected; ++n) {
        memset(out, 'x', sizeof out);
        assert(!format(out, n, token, -1, nullptr, nullptr));
        assert(out[n] == 'x' && (!n || out[0] == 0));
    }
    assert(!format(out, sizeof out, nullptr, -1, "", ""));
    assert(!format(out, sizeof out, token, 2, "v1", "v2"));
    assert(!format(out, sizeof out, token, -2, "v1", "v2"));
    assert(!format(out, sizeof out, token, 0, nullptr, "minor"));
    assert(!format(out, sizeof out, token, 1, "v1", ""));
    assert(format(out, sizeof out, token, 0, "none", "major"));
    assert(strstr(out, "GitHub 系统状态有变化\\n之前  none\\n现在  major"));
    assert(format(out, sizeof out, token, 1, "旧版🙂", "v2\"\\\t\r\n\001"));
    assert(strstr(out, R"(Requests 最新版本有变化\n之前  旧版🙂\n现在  v2\"\\\u0009\u000d\u000a\u0001)"));
    assert(format(out, sizeof out, token, 1, "v1", R"(v2","topic":"other)"));
    assert(!strstr(out, R"("topic":)"));
    assert(!format(out, sizeof out, token, 1, "v1", "\xf0\x9f\x98"));
    assert(!format(out, sizeof out, token, 1, "v1", "\xed\xa0\x80"));
    assert(!format(out, sizeof out, token, 1, "v1", "\xc0\x81"));
    assert(!out[0]);
}

static void replies() {
    using pwwx::parseCode;
    assert(parseCode(nullptr) == -1);
    assert(parseCode(" \n { \"code\" : 200,\t\"msg\":\"成功\" } \r\n") == 200);
    assert(parseCode(R"({"code":999})") == 999);
    assert(parseCode(R"({"code":100})") == 100);
    assert(parseCode(R"({"c\u006fde":905,"data":null})") == 905);
    assert(parseCode(R"({"msg":"\"code\":200","code":903})") == 903);
    assert(parseCode(R"({"data":[true,false,null,-5.4E+7,{"code":200}], "code":900})") == 900);
    assert(parseCode(R"({"code":600,"data":{"code":200},"msg":"\ud83d\ude0a 🙂"})") == 600);
    const char *bad[] = {
        "", "{}", "[]", R"([{"code":200}])", R"({"data":{"code":200}})",
        R"({"msg":"\"code\":200"})", R"({"code\u0000":200})", R"({"codes":200})",
        R"({"code":"200"})", R"({"code":true})", R"({"code":null})", R"({"code":[]})",
        R"({"code":-200})", R"({"code":0})", R"({"code":0200})", R"({"code":99})",
        R"({"code":1000})", R"({"code":200.0})", R"({"code":200e0})",
        R"({"code":2147483649000})", R"({"code":200,"code":905})",
        R"({"code":900,"\u0063ode":200})", R"({"code":200} OK)", R"({"code":200}{})",
        R"({"code":200,})", R"({"code":200,"data":[1,]})", R"({"code":200,"x":00})",
        R"({"code":200,"msg":"\uD800"})", R"({"code":200,"msg":"\uDD00"})",
        R"({"code":200,"msg":"\x"})", "{\"code\":200,\"msg\":\"\xf4\x90\x80\x80\"}",
        "{\"code\":200,\"msg\":\"\n\"}", R"({"code":200,"x":[[[[[[[[[[[[[1]]]]]]]]]]]]]})"
    };
    for (const char *s : bad) assert(parseCode(s) == -1);
    char text[] = R"({"code":200,"data":[true,1.5E2,null,false,"\ud83d\ude0a🙂"]})";
    assert(parseCode(text) == 200);
    for (size_t i = 0; text[i]; ++i) {
        char c = text[i];
        text[i] = 0;
        assert(parseCode(text) == -1);
        text[i] = c;
    }
}

int main() {
    tokens();
    payloads();
    replies();
    puts("pushpayload tests passed");
}
