#pragma once
#include <stdint.h>
#include <string.h>

namespace pocket_face {
struct Screen {
  uint8_t *buf;
  int dx, dy;
  Screen(uint8_t *frame, int x=0, int y=0):buf(frame),dx(x),dy(y){}
  void dot(int x,int y,bool on=true) {
    x+=dx; y+=dy;
    if ((unsigned)x>=128 || (unsigned)y>=64) return;
    uint8_t &v=buf[(y/8)*128+x], k=uint8_t(1u<<(y&7));
    if(on) v|=k; else v&=uint8_t(~k);
  }
  void box(int x,int y,int w,int h,bool on=true) {
    for(int j=0;j<h;++j) for(int i=0;i<w;++i) dot(x+i,y+j,on);
  }
  void text(int x,int y,const char *s,bool on=true) {
    // Printable ASCII. Top pixel is bit zero. One gutter column.
    static const uint8_t glyphs[][5]={
      {0,0,0,0,0},{0,0,95,0,0},{0,7,0,7,0},{20,127,20,127,20},
      {36,42,127,42,18},{35,19,8,100,98},{54,73,85,34,80},{0,0,7,0,0},
      {0,28,34,65,0},{0,65,34,28,0},{20,8,62,8,20},{8,8,62,8,8},
      {0,80,48,0,0},{8,8,8,8,8},{0,96,96,0,0},{32,16,8,4,2},
      {62,81,73,69,62},{0,66,127,64,0},{98,81,73,73,70},{34,65,73,73,54},
      {24,20,18,127,16},{39,69,69,69,57},{60,74,73,73,48},{1,113,9,5,3},
      {54,73,73,73,54},{6,73,73,41,30},{0,54,54,0,0},{0,86,54,0,0},
      {8,20,34,65,0},{20,20,20,20,20},{0,65,34,20,8},{2,1,81,9,6},
      {62,65,93,85,94},{126,9,9,9,126},{127,73,73,73,54},{62,65,65,65,34},
      {127,65,65,34,28},{127,73,73,73,65},{127,9,9,9,1},{62,65,73,73,122},
      {127,8,8,8,127},{0,65,127,65,0},{32,64,65,63,1},{127,8,20,34,65},
      {127,64,64,64,64},{127,2,12,2,127},{127,4,8,16,127},{62,65,65,65,62},
      {127,9,9,9,6},{62,65,81,33,94},{127,9,25,41,70},{38,73,73,73,50},
      {1,1,127,1,1},{63,64,64,64,63},{31,32,64,32,31},{63,64,56,64,63},
      {99,20,8,20,99},{7,8,112,8,7},{97,81,73,69,67},{0,127,65,65,0},
      {2,4,8,16,32},{0,65,65,127,0},{4,2,1,2,4},{64,64,64,64,64},
      {0,1,2,0,0},{32,84,84,84,120},{127,72,68,68,56},{56,68,68,68,32},
      {56,68,68,72,127},{56,84,84,84,24},{8,126,9,1,2},{12,82,82,82,62},
      {127,8,4,4,120},{0,68,125,64,0},{32,64,68,61,0},{127,16,40,68,0},
      {0,65,127,64,0},{124,4,120,4,120},{124,8,4,4,120},{56,68,68,68,56},
      {124,20,20,20,8},{8,20,20,24,124},{124,8,4,4,8},{72,84,84,84,32},
      {4,63,68,64,32},{60,64,64,32,124},{28,32,64,32,28},{60,64,48,64,60},
      {68,40,16,40,68},{12,80,80,80,60},{68,100,84,76,68},{0,8,54,65,0},
      {0,0,127,0,0},{0,65,54,8,0},{8,4,8,16,8}
    };
    if(!s) return;
    for(;x+5<=128 && *s;++s,x+=6) {
      unsigned ch=uint8_t(*s);
      const uint8_t *g=glyphs[(ch>=32 && ch<=126)?ch-32:31];
      for(int i=0;i<5;++i) for(int j=0;j<7;++j)
        if(g[i]&(1u<<j)) dot(x+i,y+j,on);
    }
  }
  void cat(uint32_t ms,uint8_t m) {
    const int tick=(ms/170)%24, bob=(tick/4)&1, tap=tick&1;
    const int y=20+bob-(m==2?2:0);
    // Ears, tabby fur, face.
    for(int i=0;i<8;++i) {
      box(6,y-5+i,i+1,1); box(29-i,y-5+i,i+1,1);
      if(i>=3 && i<=5) {dot(7,y-5+i,false);dot(28,y-5+i,false);}
    }
    box(7,y,22,17); box(5,y+2,26,13);box(4,y+5,28,8);
    for(int i=-1;i<=1;++i) box(17+i*4,y,2,i?3:5,false);
    for(int s=0;s<2;++s) {
      int x=s?23:11;
      if(m==2 || m==5) {box(x-1,y+7,4,1,false);box(x,y+6,2,1,false);}
      else if(tick==16 || m==4) box(x-1,y+8,4,1,false);
      else box(x+(m==1),y+(m==3?5:6),2,4,false);
      box(s?28:4,y+8,4,1,false);box(s?29:4,y+11,3,1,false);
      box(s?31:1,y+10,4,1);box(s?31:1,y+12,4,1);
    }
    box(17,y+10,2,2,false);
    box(15,y+12,2,1,false);box(19,y+12,2,1,false);
    box(9,y+18,18,10);box(16,y+18,4,2,false);box(17,y+21,2,5,false);
    // Monitor and animated terminal.
    box(23,34,22,14,false);box(24,35,20,12);box(26,37,16,8,false);
    if(m==1) {box(28,39,4+tick%9,1);box(28,42,3+tick%6,1);}
    else text(31,38,m==2?"!":m==3?"?":m==4?"#":m==5?"D":">");
    box(32,47,4,2);box(28,49,12,1);
    box(9,47,15,3,false);box(10,49,14,1);
    box(12,46-(m==1?tap:0),4,2);box(19,46-(m==1?!tap:0),4,2);
    // Coffee with moving steam and desk.
    box(1,41,9,9,false);box(2,42,7,7);box(1,43,2,4);dot(1,45,false);
    box(4,38-bob,1,2);dot(5,37-bob);dot(7,39-bob);box(0,51,45,1);
    if(m==3) text(36,16+bob,"?");
    if(m==2 || m==5) text(36,15+tap,"*");
    if(m==4) text(35,16+bob,"Z");
    if(m==1) for(int i=0;i<3;++i) box(34+i*4,21-(i==tick%3?2:0),2,2);
  }
};
}
inline void drawFace(uint8_t *frame,uint32_t nowMs,uint8_t mode,const char *title,
                     const char *line1,const char *line2,const char *footer) {
  if(!frame) return;
  memset(frame,0,1024);
  pocket_face::Screen p={frame};
  p.box(0,0,128,11);p.text(1,2,title,false);
  p.cat(nowMs,mode);
  p.text(49,22,line1);p.text(49,36,line2);
  p.box(0,54,128,1);p.text(1,57,footer);
}
