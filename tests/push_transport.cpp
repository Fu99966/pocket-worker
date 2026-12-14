// clang++ -std=c++11 -Itests/fake tests/push_transport.cpp -o /tmp/push_transport
#include "../pocket/push.h"

using std::string;
using std::to_string;
static const string ok = "\r\nOK\r\n";
static const string connectPrompt = "\r\nCONNECT\r\n";
static const string body = u8R"({"token":"Test_0123-abCDeF","title":"口袋打工人","content":"有变化🙂","channel":"clawbot","template":"txt"})";

static void prepareCA(bool existing, bool corrupt = false) {
    cell.at("AT");
    cell.at("ATE0");
    cell.at("AT+CPIN?", "+CPIN: READY" + ok);
    cell.at("AT+CEREG?", "+CEREG: 0,1" + ok);
    cell.at("AT+QIACT?", "+QIACT: 1,1,1,\"192.0.2.1\"" + ok);
    cell.at("AT+CCLK?", "+CCLK: \"26/12/14,15:00:10+32\"" + ok);
    string pem = PW_PUSH_CA;
    const string size = to_string(pem.size());
    if (existing) {
        cell.at(R"(AT+QFLST="UFS:*")", "+QFLST: \"UFS:pwpush.pem\"," + size + ok);
    } else {
        cell.at(R"(AT+QFLST="UFS:*")");
        cell.at(R"(AT+QFUPL="UFS:pwpush.pem",)" + size + ",30", connectPrompt);
        cell.expect(pem, "\r\n+QFUPL: " + size + ",1234" + ok);
    }
    if (corrupt) pem.at(100) ^= 1;
    cell.at(R"(AT+QFDWL="UFS:pwpush.pem")",
            connectPrompt + pem + "\r\n+QFDWL: " + size + ",1234" + ok);
}

static void submit(const string &response, bool existingCA = true) {
    prepareCA(existingCA);
    const char *settings[] = {
        R"(AT+QHTTPCFG="reset")",
        R"(AT+QSSLCFG="sslversion",3,3)",
        R"(AT+QSSLCFG="ciphersuite",3,0XC02F)",
        R"(AT+QSSLCFG="seclevel",3,1)",
        R"(AT+QSSLCFG="cacert",3,"UFS:pwpush.pem")",
        R"(AT+QSSLCFG="sni",3,1)",
        R"(AT+QSSLCFG="ignorelocaltime",3,0)",
        R"(AT+QSSLCFG="ignoreinvalidcertsign",3,0)",
        R"(AT+QSSLCFG="ignoremulticertchainverify",3,0)",
        R"(AT+QSSLCFG="ignorecertitem",3,0)",
        R"(AT+QHTTPCFG="sslctxid",3)",
        R"(AT+QHTTPCFG="contextid",1)",
        R"(AT+QHTTPCFG="rspout/auto",0)",
        R"(AT+QHTTPCFG="responseheader",0)",
        R"(AT+QHTTPCFG="requestheader",0)",
        R"(AT+QHTTPCFG="header","User-Agent: PocketWorker")",
        R"(AT+QHTTPCFG="contenttype",4)"
    };
    for (const char *setting : settings) cell.at(setting);
    const string url = "https://www.pushplus.plus/send";
    cell.at("AT+QHTTPURL=" + to_string(url.size()) + ",30", connectPrompt);
    cell.expect(url, ok);
    cell.at("AT+QHTTPPOST=" + to_string(body.size()) + ",30,60", connectPrompt);
    cell.expect(body, ok + response);
}

static void check(const char *name, int code = 0) {
    const pwwx::Outcome out = pwwx::post(body.c_str());
    assert(!strcmp(out.name, name) && out.code == code);
    assert(cell.done());
    for (char c : pwnet::line) assert(!c);
    for (char c : pwnet::result) assert(!c);
    assert(Serial.log.str().find("Test_0123-abCDeF") == string::npos);
    assert(Serial.log.str().find("private-reply") == string::npos);
}

int main() {
    const string accepted = R"({"code":200,"msg":"成功","data":"private-reply"})";
    submit("+QHTTPPOST: 0,200," + to_string(accepted.size()) + "\r\n", false);
    cell.at("AT+QHTTPREAD=30", connectPrompt + accepted + ok + "+QHTTPREAD: 0\r\n");
    check("ACCEPTED", 200);

    submit("+QHTTPPOST: 0,200\r\n"); // no Content-Length
    cell.at("AT+QHTTPREAD=30", connectPrompt + R"({"code":903,"msg":"拒绝"})" + ok + "+QHTTPREAD: 0\r\n");
    check("REJECTED", 903);

    submit("+QHTTPPOST: 0,302,0\r\n");
    check("HTTP", 302);
    submit("+QHTTPPOST: 0,503,0\r\n");
    check("HTTP", 503);
    submit("+QHTTPPOST: 702\r\n");
    check("UNKNOWN");

    submit(""); // body accepted by modem, no completion URC
    const uint32_t start = millis(), before = ticks;
    check("UNKNOWN");
    assert(millis() - start == 65000 && ticks > before);

    prepareCA(true, true); // a same-size but altered CA blocks all HTTP commands
    check("NETWORK");
    puts("push_transport tests passed");
}
