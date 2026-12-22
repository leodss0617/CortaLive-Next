package br.com.cortalive.next;
import android.app.Activity;
import android.graphics.Color;
import android.view.View;
import android.webkit.*;
import android.widget.*;
import java.io.ByteArrayInputStream;
import java.net.URI;
import java.util.Collections;

final class InlineKickChat {
 private final FrameLayout parent;
 private final LinearLayout panel;
 private final WebView browser;
 private final TextView status;
 private String channel;
 private boolean failed;
 static boolean channel(String value){return value!=null&&value.matches("[a-z0-9_-]{1,25}");}
 static String page(String slug){if(!channel(slug))throw new IllegalArgumentException();return "https://kick.com/popout/"+slug+"/chat";}
 static boolean isPage(String url,String slug){
  try{URI u=new URI(url);return channel(slug)&&"https".equals(u.getScheme())&&"kick.com".equals(u.getHost())&&u.getUserInfo()==null&&u.getPort()==-1&&("/popout/"+slug+"/chat").equals(u.getRawPath())&&u.getRawQuery()==null;}
  catch(Exception e){return false;}
 }
 static boolean resource(String url){
  try{URI u=new URI(url);String h=u.getHost();return "https".equals(u.getScheme())&&h!=null&&u.getUserInfo()==null&&u.getPort()==-1&&
      (h.equals("kick.com")||h.endsWith(".kick.com")||h.equals("pusher.com")||h.endsWith(".pusher.com"));}
  catch(Exception e){return false;}
 }
 InlineKickChat(Activity owner,FrameLayout parent){
  this.parent=parent;
  panel=new LinearLayout(owner);panel.setOrientation(LinearLayout.VERTICAL);
  panel.setBackgroundColor(0xff0d141d);panel.setVisibility(View.GONE);panel.setClipChildren(true);
  LinearLayout header=new LinearLayout(owner);
  status=new TextView(owner);status.setTextColor(0xffe3f4ed);status.setPadding(10,6,0,6);
  header.addView(status,new LinearLayout.LayoutParams(0,-2,1));
  Button retry=new Button(owner);retry.setText("↻");retry.setContentDescription("Recarregar chat da Kick");
  retry.setOnClickListener(v->{if(channel!=null)load();});header.addView(retry);
  panel.addView(header,new LinearLayout.LayoutParams(-1,-2));
  browser=new WebView(owner);browser.setBackgroundColor(Color.rgb(13,20,30));
  // This WebView is independent: no native bridge, no local engine, no OAuth data.
  WebSettings s=browser.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
  s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
  s.setJavaScriptCanOpenWindowsAutomatically(false);s.setSupportMultipleWindows(false);s.setSafeBrowsingEnabled(true);
  CookieManager.getInstance().setAcceptThirdPartyCookies(browser,false);
  browser.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){
    String url=r.getUrl().toString();return r.isForMainFrame()?!isPage(url,channel):!resource(url);
   }
   @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
    String url=r.getUrl().toString();
    if(r.isForMainFrame()?isPage(url,channel):resource(url))return null;
    return new WebResourceResponse("text/plain","UTF-8",403,"Not allowed",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
   }
   @Override public void onPageFinished(WebView v,String u){if(!failed&&isPage(u,channel))status.setText("Chat oficial da Kick");}
   @Override public void onReceivedError(WebView v,WebResourceRequest r,WebResourceError e){if(r.isForMainFrame())failure();}
   @Override public void onReceivedHttpError(WebView v,WebResourceRequest r,WebResourceResponse e){if(r.isForMainFrame()&&e.getStatusCode()>=400)failure();}
  });
  panel.addView(browser,new LinearLayout.LayoutParams(-1,0,1));parent.addView(panel,new FrameLayout.LayoutParams(1,1));
 }
 private void failure(){failed=true;status.setText("O chat não carregou. Toque em ↻");}
 private void load(){failed=false;status.setText("Abrindo chat da Kick…");browser.loadUrl(page(channel));}
 void show(String slug,int[] box){
  if(!channel(slug))return;
  boolean change=!slug.equals(channel);channel=slug;
  FrameLayout.LayoutParams p=new FrameLayout.LayoutParams(box[2],box[3]);p.leftMargin=box[0];p.topMargin=box[1];panel.setLayoutParams(p);
  if(panel.getVisibility()!=View.VISIBLE){panel.setVisibility(View.VISIBLE);browser.onResume();}
  if(change)load();
 }
 void hide(){if(panel.getVisibility()==View.VISIBLE){panel.setVisibility(View.GONE);browser.onPause();}}
 void destroy(){hide();browser.stopLoading();panel.removeView(browser);parent.removeView(panel);browser.destroy();}
}
