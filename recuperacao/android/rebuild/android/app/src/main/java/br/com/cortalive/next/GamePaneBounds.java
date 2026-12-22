package br.com.cortalive.next;
final class GamePaneBounds {
 static int[] rect(double x,double y,double w,double h,double vw,double vh,int pw,int ph){
  for(double v:new double[]{x,y,w,h,vw,vh})if(Double.isNaN(v)||Double.isInfinite(v))return null;
  if(vw<130||vh<120||pw<=0||ph<=0||x<0||y<36||w<80||h<80||x+w>vw+1||y+h>vh+1)return null;
  double s=pw/vw;
  int a=(int)Math.round(x*s),b=(int)Math.round(y*s),r=(int)Math.round((x+w)*s),e=(int)Math.round((y+h)*s);
  if(a<0||b<0||r>pw+2||e>ph+2||r<=a||e<=b)return null;
  return new int[]{a,b,Math.min(r,pw)-a,Math.min(e,ph)-b};
 }
}
