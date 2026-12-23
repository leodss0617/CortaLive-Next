package br.com.cortalive.next;

import android.app.Activity;
import android.graphics.Color;
import android.os.Build;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.ByteArrayInputStream;
import java.util.Collections;

final class InlinePokeIdle {
 private final Activity owner;
 private final FrameLayout frame;
 private final LinearLayout panel,bar;
 private final WebView game;
 private final TextView state;
 private final Button full;
 private boolean visible,fullscreen,loaded,failed,keptBefore,parked;
 private int[] last;
 InlinePokeIdle(Activity owner,FrameLayout frame){
  this.owner=owner;this.frame=frame;
  panel=new LinearLayout(owner){
   @Override public boolean dispatchTouchEvent(MotionEvent event){
    return !parked&&super.dispatchTouchEvent(event);
   }
  };panel.setOrientation(LinearLayout.VERTICAL);
  panel.setBackgroundColor(0xff101c28);panel.setVisibility(View.GONE);
  panel.setClipChildren(true);panel.setClipToPadding(true);
  bar=new LinearLayout(owner);bar.setOrientation(LinearLayout.HORIZONTAL);bar.setGravity(Gravity.CENTER_VERTICAL);
  state=new TextView(owner);state.setTextColor(0xffe3f4ed);state.setText("Carregando Poké Idle…");
  state.setPadding(dp(9),0,0,0);state.setMaxLines(1);
  bar.addView(state,new LinearLayout.LayoutParams(0,dp(42),1f));state.setGravity(Gravity.CENTER_VERTICAL);
  Button retry=new Button(owner);retry.setAllCaps(false);retry.setMinWidth(0);retry.setText("↻");
  retry.setContentDescription("Recarregar Poké Idle");bar.addView(retry,new LinearLayout.LayoutParams(dp(46),dp(48)));
  full=new Button(owner);full.setAllCaps(false);full.setText("Tela cheia");
  bar.addView(full,new LinearLayout.LayoutParams(-2,dp(48)));
  panel.addView(bar,new LinearLayout.LayoutParams(-1,-2));
  game=new WebView(owner);game.setBackgroundColor(Color.rgb(13,20,30));
  // Separate native WebView: no JavaScript interface, dashboard URL or credentials.
  WebSettings s=game.getSettings();
  s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);
  s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
  s.setSupportMultipleWindows(false);s.setJavaScriptCanOpenWindowsAutomatically(false);
  s.setUseWideViewPort(true);s.setLoadWithOverviewMode(true);
  if(Build.VERSION.SDK_INT>=26)s.setSafeBrowsingEnabled(true);
  CookieManager.getInstance().setAcceptThirdPartyCookies(game,false);
  game.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest req){
    String u=req.getUrl().toString();
    return req.isForMainFrame()?!GameOrigin.game(u):!GameOrigin.resource(u);
   }
   @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest req){
    if(GameOrigin.resource(req.getUrl().toString()))return null;
    return new WebResourceResponse("text/plain","UTF-8",403,"Blocked resource",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
   }
   @Override public void onPageFinished(WebView v,String u){
    if(!failed&&GameOrigin.game(u))state.setText("Poké Idle");
   }
   @Override public void onReceivedError(WebView v,WebResourceRequest req,WebResourceError err){
    if(req.isForMainFrame()){failed=true;state.setText("Não carregou. Toque em ↻");}
   }
   @Override public void onReceivedHttpError(WebView v,WebResourceRequest req,WebResourceResponse err){
    if(req.isForMainFrame()&&err.getStatusCode()>=400){failed=true;state.setText("Não carregou. Toque em ↻");}
   }
  });
  game.setWebChromeClient(new WebChromeClient());
  panel.addView(game,new LinearLayout.LayoutParams(-1,0,1f));
  retry.setOnClickListener(v->load());
  full.setOnClickListener(v->setFull(!fullscreen));
  frame.addView(panel,new FrameLayout.LayoutParams(1,1));
 }
 private int dp(int n){return Math.round(n*owner.getResources().getDisplayMetrics().density);}
 private void load(){failed=false;loaded=true;state.setText("Carregando Poké Idle…");game.loadUrl(GameOrigin.HOME);}
 // Warm up the same isolated WebView without displaying it or holding the screen awake.
 void preload(){
  if(loaded)return;
  panel.setLayoutParams(new FrameLayout.LayoutParams(-1,-1));
  panel.setVisibility(View.INVISIBLE);
  load();
 }
 private void place(){
  if(!visible||last==null)return;
  FrameLayout.LayoutParams p=fullscreen?new FrameLayout.LayoutParams(-1,-1):new FrameLayout.LayoutParams(last[2],last[3]);
  if(!fullscreen){p.leftMargin=last[0];p.topMargin=last[1];}
  panel.setLayoutParams(p);
 }
 void show(int[] bounds){
  last=bounds;
  if(!visible){
   parked=false;resetScale();visible=true;panel.setVisibility(View.VISIBLE);
   keptBefore=(owner.getWindow().getAttributes().flags&WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)!=0;
   owner.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
   if(!loaded)load();
  }
  if(!fullscreen)place();
 }
 private void releaseScreen(){
  if(visible&&!keptBefore)owner.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
 }
 void park(){
  if(!loaded||last==null||frame.getWidth()<dp(140)||frame.getHeight()<dp(260)){hide();return;}
  if(fullscreen)setFull(false);
  releaseScreen();
  visible=false;parked=true;
  // Show a real miniature of the same page. It does not consume touches
  // or ask Android to keep the screen awake when the user is on another tab.
  float scale=Math.min(dp(76)/(float)last[2],dp(94)/(float)last[3]);
  if(scale<=0||scale>=1f){hide();return;}
  FrameLayout.LayoutParams p=new FrameLayout.LayoutParams(last[2],last[3]);
  p.leftMargin=Math.max(0,frame.getWidth()-Math.round(last[2]*scale)-dp(10));
  p.topMargin=Math.max(0,frame.getHeight()-Math.round(last[3]*scale)-dp(82));
  panel.setPivotX(0f);panel.setPivotY(0f);
  panel.setScaleX(scale);panel.setScaleY(scale);
  panel.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
  panel.setLayoutParams(p);panel.setVisibility(View.VISIBLE);
 }
 private void resetScale(){
  panel.setScaleX(1f);panel.setScaleY(1f);
  panel.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_AUTO);
 }
 void hide(){
  if(!visible&&!parked)return;
  if(fullscreen)setFull(false);
  releaseScreen();visible=false;parked=false;
  panel.setVisibility(View.GONE);resetScale();
 }
 private void setFull(boolean value){
  if(!visible)return;
  fullscreen=value;full.setText(value?"Sair da tela cheia":"Tela cheia");
  if(Build.VERSION.SDK_INT>=30){
    WindowInsetsController c=owner.getWindow().getInsetsController();
    if(c!=null){if(value){c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);c.hide(WindowInsets.Type.systemBars());}else c.show(WindowInsets.Type.systemBars());}
  }else owner.getWindow().getDecorView().setSystemUiVisibility(value?(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY):0);
  place();
 }
 boolean back(){
  if(!visible)return false;
  if(fullscreen){setFull(false);return true;}
  android.webkit.WebBackForwardList h=game.copyBackForwardList();
  int prev=h.getCurrentIndex()-1;
  if(prev>=0&&h.getItemAtIndex(prev)!=null&&GameOrigin.game(h.getItemAtIndex(prev).getUrl()))game.goBack();
  return true;
 }
 void pause(){game.onPause();}
 void resume(){game.onResume();}
 void destroy(){hide();game.stopLoading();panel.removeView(game);frame.removeView(panel);game.destroy();}
}
