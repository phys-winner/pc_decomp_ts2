/* SGSR 1 for one lookup. Taken from Snapdragon Game Super Resolution 1 (upstream d926f074, the mobile
 * RGBA shader sgsr1.frag) in the form Heroes V's port gave it (android/host/d3d9_filter.h
 * d3d_ui_sgsr_glsl): the green edge vote and its 8/255 threshold, the 12-tap footprint, the polynomial
 * weight and the 23/255 limit are upstream's. Different here: the base colour is the sampler's own
 * result, so a pixel the filter leaves alone is exactly the unfiltered one; the taps are gathers at
 * texel corners; a footprint with varying alpha (glyphs, the outline of an icon) keeps the
 * base; past the edge of the picture's cut (port_fog) its last texels repeat. With alpha constant over the footprint the
 * same steps serve straight and premultiplied colour, emission at zero alpha included.
 * This file travels in the APK as assets/licenses/sgsr1.txt.
 *
 * Licence of Snapdragon Game Super Resolution (the shader itself: Copyright (c) 2025, Qualcomm
 * Innovation Center, Inc. All rights reserved.):
 *
 * Copyright (c) 2023, Qualcomm Innovation Center, Inc. All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *    this list of conditions and the following disclaimer in the documentation
 *    and/or other materials provided with the distribution.
 *
 * 3. Neither the name of the copyright holder nor the names of its contributors
 *    may be used to endorse or promote products derived from this software
 *    without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
 * AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
 * LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
 * CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 *
 * SPDX-License-Identifier: BSD-3-Clause
 */
#ifndef SGSR1_H
#define SGSR1_H
static const char sgsr1_ui_glsl[] =
    "// Copyright (c) 2025, Qualcomm Innovation Center, Inc. All rights reserved.\n"
    "// SPDX-License-Identifier: BSD-3-Clause\n"
    "vec2 vpSgsrWeight(float dx,float dy,float c,float dev){\n"
    " float x=(dx*dx+dy*dy)*0.55+clamp(abs(c)*dev,0.0,1.0),a=x-4.0,b=x*a-a;\n"
    " a*=a;b*=a;return vec2(b,b*c);}\n"
    "vec4 vpSgsr(highp sampler2D image,highp vec2 uv,highp vec2 size,vec4 plain,bool opaque,bool premul){\n"
    " highp vec2 src=uv*size-0.5,first=max(floor(port_fog.xy*size),vec2(0.0)),last=min(floor(port_fog.zw*size),size-1.0);\n"
    " if(any(lessThan(last,first+1.0)))return plain;\n"
    " highp vec2 q=clamp(floor(src),first,last-1.0),at=(q+1.0)/size;\n"
    " vec4 mid=textureGather(image,at,1);\n"                      /* x (0,1) y (1,1) z (1,0) w (0,0) */
    " if(abs(mid.w-mid.x)+abs(plain.g-mid.x)+abs(plain.g-mid.w)<=8.0/255.0)return plain;\n"
    /* The eight neighbouring gathers share one coordinate. Offsets are whole texels. */
    " bvec2 lowEnd=lessThan(q,first+0.5),highEnd=greaterThan(q,last-1.5);\n"
    " if(!opaque){\n"
    "  vec4 a0=textureGatherOffset(image,at,ivec2(-1,0),3),a1=textureGatherOffset(image,at,ivec2(1,0),3),a2=textureGatherOffset(image,at,ivec2(0,-1),3),a3=textureGatherOffset(image,at,ivec2(0,1),3);\n"
    "  if(lowEnd.x)a0=a0.yyzz;if(highEnd.x)a1=a1.xxww;if(lowEnd.y)a2=a2.xyyx;if(highEnd.y)a3=a3.wzzw;\n"
    "  vec4 lo=min(min(a0,a1),min(a2,a3)),hi=max(max(a0,a1),max(a2,a3));\n"
    "  if(min(min(lo.x,lo.y),min(lo.z,lo.w))!=max(max(hi.x,hi.y),max(hi.z,hi.w)))return plain;}\n"
    " float mean=dot(mid,vec4(0.25));\n"
    " vec4 left=textureGatherOffset(image,at,ivec2(-1,0),1)-mean,right=textureGatherOffset(image,at,ivec2(1,0),1)-mean;\n"
    " vec4 up=textureGatherOffset(image,at,ivec2(0,-1),1)-mean,down=textureGatherOffset(image,at,ivec2(0,1),1)-mean;\n"
    /* past the rim of the picture's cut its last texels repeat */
    " if(lowEnd.x)left=left.yyzz;if(highEnd.x)right=right.xxww;if(lowEnd.y)up=up.xyyx;if(highEnd.y)down=down.wzzw;\n"
    " float sum=dot(abs(left)+abs(right)+abs(vec4(up.w,up.z,down.y,down.x)),vec4(1.0));\n"
    " if(sum<=0.0)return plain;\n"
    " vec2 p=clamp(src-q,0.0,1.0);float dev=2.181818/sum;\n"
    " vec2 w=vpSgsrWeight(p.x,p.y+1.0,up.w,dev)+vpSgsrWeight(p.x-1.0,p.y+1.0,up.z,dev)\n"
    "  +vpSgsrWeight(p.x-1.0,p.y-2.0,down.y,dev)+vpSgsrWeight(p.x,p.y-2.0,down.x,dev)\n"
    "  +vpSgsrWeight(p.x+1.0,p.y-1.0,left.x,dev)+vpSgsrWeight(p.x,p.y-1.0,left.y,dev)\n"
    "  +vpSgsrWeight(p.x,p.y,left.z,dev)+vpSgsrWeight(p.x+1.0,p.y,left.w,dev)\n"
    "  +vpSgsrWeight(p.x-1.0,p.y-1.0,right.x,dev)+vpSgsrWeight(p.x-2.0,p.y-1.0,right.y,dev)\n"
    "  +vpSgsrWeight(p.x-2.0,p.y,right.z,dev)+vpSgsrWeight(p.x-1.0,p.y,right.w,dev);\n"
    " if(abs(w.x)<0.00001)return plain;\n"
    " float lo=min(min(left.y,left.z),min(right.x,right.w)),hi=max(max(left.y,left.z),max(right.x,right.w));\n"
    " float delta=clamp(clamp(2.0*w.y/w.x,lo,hi)-(plain.g-mean),-23.0/255.0,23.0/255.0);\n"
    " return vec4(clamp(plain.rgb+delta,0.0,premul?plain.a:1.0),plain.a);}\n";
#endif
