package br.com.cortalive.next;
import java.net.URI;
import java.util.Locale;
public final class TikTokNavigation {
 public static final String HOME="https://www.tiktok.com/";
 private TikTokNavigation(){}
 public static boolean allowed(String url) {
  if(url==null||url.length()>16384)return false;
  try {
   URI uri=new URI(url);
   String h=uri.getHost();
   if(!"https".equalsIgnoreCase(uri.getScheme())||h==null||uri.getRawUserInfo()!=null||(uri.getPort()!=-1&&uri.getPort()!=443))return false;
   h=h.toLowerCase(Locale.ROOT);
   return h.equals("tiktok.com")||h.endsWith(".tiktok.com");
  } catch(Exception e) {return false;}
 }
 public static boolean resource(String value) {
  if(value==null)return false;
  try{
   URI u=new URI(value);
   String h=u.getHost();
   if(!"https".equalsIgnoreCase(u.getScheme())||u.getRawUserInfo()!=null||h==null||(u.getPort()!=-1&&u.getPort()!=443))return false;
   h=h.toLowerCase(Locale.ROOT);
   // Reject local or numeric hosts; default WebView HTTPS and origin checks still apply.
   return h.matches("[a-z0-9-]+(\\.[a-z0-9-]+)+") && h.matches(".*\\.[a-z][a-z0-9-]*") && !h.endsWith(".local") && !h.endsWith(".localhost") && !h.endsWith(".internal");
  }catch(Exception e){return false;}
 }
}
