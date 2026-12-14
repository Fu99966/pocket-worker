// clang++ -std=c++11 tests/display_link.cpp -o /tmp/pw-display-link && /tmp/pw-display-link
#include <cassert>
#include <cstdio>
#include <string>
#include "../pocket/display_link.h"

using namespace pwoled;

static void vocabulary() {
  const struct { const char *word; Model value; } models[]={
    {"CODEX",CODEX},{"OLLAMA",OLLAMA},{"CUSTOM",CUSTOM},{"LOCAL",LOCAL}
  };
  const struct { const char *word; Stage value; } stages[]={
    {"READY",READY},{"THINK",THINK},{"SPEAK",SPEAK},{"ANSWER",ANSWER},
    {"ERROR",ERROR_STATE},{"OFFLINE",OFFLINE},{"OFF",OFF}
  };
  Link link;
  uint32_t t=0;
  assert(!link.online(t) && link.elapsed(t)==0);
  for(const auto &m:models)for(const auto &s:stages){
    const std::string line=std::string(m.word)+" "+s.word;
    assert(link.control(line.c_str(),t));
    assert(link.online(t) && link.model()==m.value && link.stage()==s.value);
    assert(link.elapsed(t)==0);
    assert(link.control(line.c_str(),t+1000));
    assert(link.elapsed(t+1500)==1500);
    t+=2000;
  }
}

static void reject() {
  Link link;
  assert(!link.control(nullptr,0));
  assert(link.control("CODEX THINK",100));
  for(const char *bad:{""," ","OFF","CODEX","CODEX "," THINK"," CODEX THINK",
      "CODEX  THINK","CODEX THINK ","CODEX\tTHINK","CODEX THINK\r","LOCAL OFF\n",
      "CodeX THINK","LOCAL ready","CODEX ERROR_STATE","CODEXX ANSWER","OLLAMA SPEAKING",
      "UNKNOWN READY","PW OLED CODEX READY","CUSTOM OFF extra","CODEX THINK\nPW KEY",
      "CODEX \xff","CUSTOM \x01","LOCAL OFFLINE!"}){
    assert(!link.control(bad,5099));
    assert(link.model()==CODEX && link.stage()==THINK);
    assert(link.online(5099) && link.elapsed(5099)==4999);
  }
  assert(!link.online(5100) && link.elapsed(5100)==0);
}

static void lease() {
  Link link;
  assert(link.control("CODEX THINK",12));
  assert(link.control("CODEX THINK",5011));
  assert(link.elapsed(7012)==7000);
  assert(link.control("OLLAMA THINK",7012));
  assert(link.elapsed(7022)==10);
  // No display poll during a disconnect. The same status starts afresh.
  assert(link.control("OLLAMA THINK",12012));
  assert(link.elapsed(12012)==0);
  assert(!link.online(17012));
  assert(link.control("OLLAMA THINK",17013));
  assert(link.elapsed(17014)==1);

  Link wrap;
  assert(wrap.control("CUSTOM ANSWER",UINT32_MAX-999));
  assert(wrap.online(0) && wrap.elapsed(0)==1000);
  assert(wrap.control("CUSTOM ANSWER",3500));
  assert(wrap.elapsed(5000)==6000);
  assert(wrap.online(8499) && !wrap.online(8500));
  assert(!wrap.online(3500)); // expired data cannot revive on a later wrap
}

int main() {
  vocabulary();
  reject();
  lease();
  puts("display_link: vocabulary, rejection, heartbeat, expiry and wrap passed");
}
