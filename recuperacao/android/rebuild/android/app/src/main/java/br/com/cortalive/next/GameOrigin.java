package br.com.cortalive.next;
import java.net.URI;
import java.util.Locale;
final class GameOrigin {
 static final String HOME="https://pokeidle.io/app";
 static String host(String value) {
   if(value==null || value.length()>3000)return null;
   try {
     URI u=new URI(value);
     if(!"https".equalsIgnoreCase(u.getScheme())||u.getRawUserInfo()!=null||u.getPort()!=-1||u.getHost()==null)return null;
     return u.getHost().toLowerCase(Locale.ROOT);
   } catch (Exception e){return null;}
 }
 static boolean game(String v){String h=host(v);return "pokeidle.io".equals(h)||"www.pokeidle.io".equals(h);}
 static boolean resource(String v){
  String h=host(v);
  return h!=null&&(h.equals("pokeidle.io")||h.endsWith(".pokeidle.io")||h.equals("challenges.cloudflare.com")||
   h.equals("static.cloudflareinsights.com")||h.equals("fonts.googleapis.com")||h.equals("fonts.gstatic.com"));
 }
}

