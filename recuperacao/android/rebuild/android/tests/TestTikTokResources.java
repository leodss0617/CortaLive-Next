package br.com.cortalive.next;
public class TestTikTokResources {
 public static void main(String[] args){
  for(String s:new String[]{"https://www.tiktok.com/","https://p16-sign.tiktokcdn-us.com/video","https://cdn.example.com/image"})if(!TikTokNavigation.resource(s))throw new AssertionError(s);
  for(String s:new String[]{"http://127.0.0.1:8766/","https://127.0.0.1/","https://[::1]/","https://localhost/","https://foo.local/","https://www.tiktok.com:8766/","https://user@tiktok.com/","file:///sdcard/file","https://device.internal/"})if(TikTokNavigation.resource(s))throw new AssertionError(s);
  System.out.println("12 resource cases passed");
 }
}
