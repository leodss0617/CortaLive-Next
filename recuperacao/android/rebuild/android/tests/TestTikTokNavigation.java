package br.com.cortalive.next;
public final class TestTikTokNavigation {
 public static void main(String[] args) {
  String[] allow={"https://www.tiktok.com/","https://www.tiktok.com/login","https://m.tiktok.com/@example","https://tiktok.com:443/","https://vm.tiktok.com/Zexample/"};
  String[] deny={"http://www.tiktok.com/","https://www.tiktok.com.evil.example/","https://bad-tiktok.com/","https://tiktok.com@evil.example/","https://evil.example@tiktok.com/","https://127.0.0.1:8766/","file:///sdcard/a","javascript:alert(1)","intent://tiktok.com/","https://www.tiktok.com:444/","https://www.tiktok.com./",null,"https://tiktok.com%2eexample.org/"};
  for(String u:allow)if(!TikTokNavigation.allowed(u))throw new AssertionError("denied "+u);
  for(String u:deny)if(TikTokNavigation.allowed(u))throw new AssertionError("allowed "+u);
  System.out.println("TikTok host policy: "+(allow.length+deny.length)+" cases passed");
 }
}
