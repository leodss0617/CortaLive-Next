package br.com.cortalive.next;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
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
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.util.Collections;

public final class PokeIdleActivity extends Activity {
 private static boolean dataConfigured;
 private WebView game;
 private LinearLayout top;
 private Button full;
 private boolean immersive;
 private android.window.OnBackInvokedCallback platformBack;
 private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
 private Button button(String s) {Button b=new Button(this);b.setText(s);b.setAllCaps(false);return b;}
 @Override public void onCreate(Bundle state){
  super.onCreate(state);
  getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
  if (Build.VERSION.SDK_INT>=28 && !dataConfigured) {
    WebView.setDataDirectorySuffix("pokeidle");
    dataConfigured=true;
  }
  FrameLayout frame=new FrameLayout(this);
  frame.setBackgroundColor(Color.rgb(13,20,30));
  LinearLayout base=new LinearLayout(this);
  base.setOrientation(LinearLayout.VERTICAL);
  frame.addView(base,new FrameLayout.LayoutParams(-1,-1));
  top=new LinearLayout(this);
  top.setOrientation(LinearLayout.HORIZONTAL);top.setGravity(Gravity.CENTER_VERTICAL);
  Button back=button("Voltar");back.setOnClickListener(v->handleBack());top.addView(back);
  TextView title=new TextView(this);title.setText("Poké Idle");title.setTextColor(Color.WHITE);title.setTextSize(17);
  top.addView(title,new LinearLayout.LayoutParams(0,-2,1f));
  Button dashboard=button("Painel");dashboard.setContentDescription("Voltar ao painel sem fechar o jogo");dashboard.setOnClickListener(v->openDashboard());top.addView(dashboard);
  Button retry=button("↻");retry.setContentDescription("Recarregar Poké Idle");retry.setOnClickListener(v->game.loadUrl(GameOrigin.HOME));top.addView(retry);
  Button whole=button("Tela cheia");whole.setOnClickListener(v->applyImmersive(true));top.addView(whole);
  base.addView(top,new LinearLayout.LayoutParams(-1,-2));
  game=new WebView(this);
  WebSettings s=game.getSettings();
  s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
  s.setAllowFileAccess(false);s.setAllowContentAccess(false);
  s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
  s.setSupportMultipleWindows(false);s.setJavaScriptCanOpenWindowsAutomatically(false);
  s.setUseWideViewPort(true);s.setLoadWithOverviewMode(true);
  if(Build.VERSION.SDK_INT>=26)s.setSafeBrowsingEnabled(true);
  CookieManager.getInstance().setAcceptThirdPartyCookies(game,false);
  // This is a separate Android process and WebView directory. Never register any dashboard bridge here.
  game.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest req) {
     String url=req.getUrl().toString();
     if (req.isForMainFrame() && !GameOrigin.game(url)) {
       Toast.makeText(PokeIdleActivity.this,"Esse link não abre dentro do jogo. Se o login externo falhar, use o e-mail no Poké Idle.",Toast.LENGTH_LONG).show();
       return true;
     }
     return !req.isForMainFrame()&&!GameOrigin.resource(url);
   }
   @Override public WebResourceResponse shouldInterceptRequest(WebView view,WebResourceRequest r) {
     String u=r.getUrl().toString();
     if (GameOrigin.resource(u))return null;
     return new WebResourceResponse("text/plain","UTF-8",403,"Blocked resource",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
   }
   @Override public void onReceivedError(WebView view,WebResourceRequest req,WebResourceError err){
    if(req.isForMainFrame())Toast.makeText(PokeIdleActivity.this,"Não carregou. Confira a internet e toque em Recarregar.",Toast.LENGTH_LONG).show();
   }
  });
  game.setWebChromeClient(new WebChromeClient());
  base.addView(game,new LinearLayout.LayoutParams(-1,0,1f));
  full=button("Sair da tela cheia");full.setVisibility(View.GONE);full.setOnClickListener(v->applyImmersive(false));
  FrameLayout.LayoutParams corner=new FrameLayout.LayoutParams(-2,dp(44),Gravity.TOP|Gravity.RIGHT);
  corner.topMargin=dp(8);corner.rightMargin=dp(8);frame.addView(full,corner);
  frame.setOnApplyWindowInsetsListener((v,insets)->{
   if(Build.VERSION.SDK_INT>=30){
    android.graphics.Insets box=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
    frame.setPadding(box.left,box.top,box.right,box.bottom);
   } else frame.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
   return insets;
  });
  setContentView(frame);
  if(Build.VERSION.SDK_INT>=33){
    platformBack=this::handleBack;
    getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,platformBack);
  }
  if(state==null||game.restoreState(state)==null)game.loadUrl(GameOrigin.HOME);
  if(state!=null&&state.getBoolean("full"))applyImmersive(true);
 }
 private void applyImmersive(boolean mode){
  immersive=mode;top.setVisibility(mode?View.GONE:View.VISIBLE);full.setVisibility(mode?View.VISIBLE:View.GONE);
  if(Build.VERSION.SDK_INT>=30) {
    WindowInsetsController c=getWindow().getInsetsController();
    if(c!=null){c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
      if(mode)c.hide(WindowInsets.Type.systemBars());else c.show(WindowInsets.Type.systemBars());}
  } else getWindow().getDecorView().setSystemUiVisibility(mode?(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY):0);
 }
 @Override public void onWindowFocusChanged(boolean focus){super.onWindowFocusChanged(focus);if(focus&&immersive)applyImmersive(true);}
 private void handleBack(){
  String previous=null;
  if(game!=null&&game.canGoBack()){
    android.webkit.WebBackForwardList history=game.copyBackForwardList();
    int index=history.getCurrentIndex()-1;
    if(index>=0 && history.getItemAtIndex(index)!=null)previous=history.getItemAtIndex(index).getUrl();
  }
  switch(GameNavigation.back(immersive,previous)){
    case LEAVE_FULLSCREEN:applyImmersive(false);return;
    case HISTORY:game.goBack();return;
    default:Toast.makeText(this,"Você continua no jogo. Toque em Painel para voltar ao CortaLive.",Toast.LENGTH_SHORT).show();
  }
 }
 private void openDashboard(){
   Intent i=new Intent(this,MainActivity.class);
   i.addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT);
   startActivity(i);
 }
 @Override public void onBackPressed(){handleBack();}
 @Override protected void onSaveInstanceState(Bundle b){super.onSaveInstanceState(b);b.putBoolean("full",immersive);if(game!=null)game.saveState(b);}
 @Override protected void onPause(){if(game!=null)game.onPause();super.onPause();}
 @Override protected void onResume(){super.onResume();if(game!=null)game.onResume();}
 @Override protected void onDestroy(){if(Build.VERSION.SDK_INT>=33&&platformBack!=null)getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(platformBack);if(game!=null){game.stopLoading();android.view.ViewGroup parent=(android.view.ViewGroup)game.getParent();if(parent!=null)parent.removeView(game);game.destroy();game=null;}super.onDestroy();}
}

