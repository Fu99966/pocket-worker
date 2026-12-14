#pragma once
#include "display_link.h"
#include "glyphs.h"
#include "face.h"
#include "room.h"
#include <stdio.h>

// The OLED is monochrome. Reserve the first 16 scanlines for a compact header,
// including on two-colour panels. Main prompts are always fixed 16 px glyphs.
namespace pwoled {
enum View : uint8_t {
  HOME, HOLD, LISTEN, FINISH, TRANSCRIBE, RECEIVED, RETRY, MIC_ERROR, CLEAN_ERROR,
  WAIT_LINK, LOCAL_ONLY, NEED_LOGIN, THINKING, READING, REPLIED, NO_REPLY, CALIBRATE,
  ONE_TAP, TAP_TEST
};
enum Input : uint8_t { BLUE_KEY, PAD_NOTE, PAD_ROOM };
using pocket_face::Screen;

inline void label(Screen &s, const char16_t *text, int y, int center=89) {
  unsigned count=0;
  while(text[count] && count<4) ++count;
  int x=center-(int(count)*18-2)/2;
  for(unsigned k=0;k<count;k++,x+=18) {
    for(const Glyph &g:glyphs) {
      if(g.code!=text[k])continue;
      for(int j=0;j<16;++j) {
        uint16_t row=g.rows[j];
        for(int i=0;i<16;++i,row<<=1)
          if(row&0x8000)s.dot(x+i,y+j);
      }
      break;
    }
  }
}

inline void header(Screen &s, Model model, const char *tag) {
  const char *brand=model==CODEX?"CODEX":model==OLLAMA?"OLLAMA":model==CUSTOM?"CUSTOM":"LOCAL";
  // A small speech balloon, provider on the left, current action on the right.
  s.box(2,1,124,12);s.box(1,2,126,10);
  s.box(6,4,10,6,false);s.box(8,10,2,1,false);
  for(int i=0;i<3;++i)s.dot(8+2*i,7);
  s.text(21,4,brand,false);
  const int right=120-int(strlen(tag))*6+1;
  s.text(right,4,tag,false);
}

inline void drawDialog(uint8_t *frame, uint32_t now, Model model, View view,
                       uint32_t ms=0, Input input=BLUE_KEY) {
  memset(frame,0,1024);
  Screen s(frame);
  const char16_t *line1=nullptr,*line2=nullptr;
  const bool pad=input!=BLUE_KEY, room=input==PAD_ROOM;
  const uint32_t limit=pad?60000u:10000u;
  const char *tag=room?"ROOM":pad?"NOTE":"B1";
  char time[14]={};
  unsigned mood=0;
  switch(view) {
    case ONE_TAP:
      tag=room?"ROOM 1/2":"NOTE 1/2";
      line1=u"再按一下"; line2=room?u"返回记录":u"进入讨论"; break;
    case TAP_TEST:
      tag=room?"ROOM TEST":"NOTE TEST";
      line1=room?u"双击返回":u"双击入室";line2=u"不录音";break;
    case HOME:
      line1=room?u"按住讨论":pad?u"按住记录":u"按住蓝键";
      line2=room?u"双击返回":pad?u"双击入室":u"灯亮再说";
      break;
    case CALIBRATE:  line1=u"松开压片"; line2=u"校准中"; tag="PAD"; break;
    case HOLD:       line1=u"别松手"; line2=u"等蓝灯亮"; if(!pad)tag="MIC"; break;
    case LISTEN:
      line1=u"我在听"; line2=room?u"松开讨论":pad?u"松开记录":u"松开发送"; mood=1;
      if(ms>limit)ms=limit;
      snprintf(time,sizeof time,"REC %02us",unsigned((ms+999)/1000));
      tag=time;
      break;
    case FINISH:     line1=u"停录中"; line2=pad?u"松开压片":u"松开蓝键"; tag="MIC"; mood=1; break;
    case TRANSCRIBE: line1=u"识别中"; if(!pad)tag="MAC"; mood=1; break;
    case RECEIVED:   line1=u"已收到"; line2=pad?u"查看电脑":u"请听电脑"; if(!pad)tag="MAC"; mood=2; break;
    case RETRY:      line1=u"请重试"; line2=u"查看电脑"; mood=3; break;
    case MIC_ERROR:  line1=u"停录异常"; line2=u"检查黑板"; tag="MIC !"; mood=3; break;
    case CLEAN_ERROR:line1=u"清理异常"; line2=u"检查黑板"; tag="MIC !"; mood=3; break;
    case WAIT_LINK:  line1=u"语音未连"; line2=u"检查电脑"; tag="USB"; mood=4; break;
    case LOCAL_ONLY: line1=u"本机指令"; line2=u"按住蓝键"; break;
    case NEED_LOGIN: line1=u"模型未连"; line2=u"查看电脑"; tag="MAC"; mood=3; break;
    case THINKING:
      line1=u"思考中"; mood=1;
      snprintf(time,sizeof time,"AI %02us",unsigned(ms>999000?999:ms/1000));
      tag=time; break;
    case READING:    line1=u"朗读中"; tag="MAC"; mood=2; break;
    case REPLIED:    line1=u"已回答"; line2=u"长按追问"; mood=2; break;
    case NO_REPLY:   line1=u"回答失败"; line2=u"查看电脑"; tag="AI !"; mood=3; break;
  }
  header(s,model,tag);
  Screen(frame,2,5).cat(now,uint8_t(mood));
  if(line1)label(s,line1,20);
  if(line2)label(s,line2,41);
  if(view==LISTEN) {
    // Actual remaining recording budget, not inferred signal strength.
    s.box(4,61,120,1);
    s.box(4,60,int(ms*120/limit),3);
  }
  if(view==TRANSCRIBE || view==THINKING) {
    for(int i=0;i<3;++i) {
      int h=int((now/300)%3)==i?6:3;
      s.box(75+12*i,49-h/2,h,h);
    }
  }
  if(view==READING) {
    // Playback indicator, not a live audio level meter.
    static const uint8_t heights[]={3,7,11,5,9,13,7,3};
    for(int i=0;i<11;++i) {
      int h=heights[(i+now/170)%8];
      s.box(62+i*5,49-h/2,3,h);
    }
  }
}

// 7x13 numerals leave space for three digits beside each 16px label.
inline void number(Screen &s,int right,int y,unsigned n) {
  static const uint8_t digits[]={0x3f,0x06,0x5b,0x4f,0x66,0x6d,0x7d,0x07,0x7f,0x6f};
  if(n>999)n=999;
  do {
    int x=right-6;
    const uint8_t bits=digits[n%10];
    if(bits&1)s.box(x+1,y,5,2);
    if(bits&2)s.box(x+5,y+1,2,5);
    if(bits&4)s.box(x+5,y+7,2,5);
    if(bits&8)s.box(x+1,y+11,5,2);
    if(bits&16)s.box(x,y+7,2,5);
    if(bits&32)s.box(x,y+1,2,5);
    if(bits&64)s.box(x+1,y+6,5,1);
    right-=8;n/=10;
  }while(n);
}
inline void drawOffice(uint8_t *frame,const pwroom::Counts &c) {
  memset(frame,0,1024);
  Screen s(frame);
  char line[24];
  s.box(2,1,124,12);s.box(1,2,126,10);
  snprintf(line,sizeof line,"AI %u/%u",c.online,c.total);
  s.text(4,4,line,false);
  snprintf(line,sizeof line,"PASS %u",c.accepted);
  s.text(124-int(strlen(line))*6,4,line,false);
  s.box(63,19,1,40);
  label(s,u"在做",18,19);number(s,59,20,c.running);
  label(s,u"待办",18,84);number(s,124,20,c.queued);
  label(s,u"待验",42,19);number(s,59,44,c.review);
  label(s,u"卡住",42,84);number(s,124,44,c.blocked);
}
} // namespace pwoled
