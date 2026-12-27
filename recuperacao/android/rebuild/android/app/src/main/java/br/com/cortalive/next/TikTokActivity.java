package br.com.cortalive.next;

import android.app.Activity;
import android.content.Intent;
import android.content.ActivityNotFoundException;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.util.Collections;

/** Separate, unprivileged browser surface for the official site. */
public final class TikTokActivity extends Activity {
 private static boolean configured;
 private WebView browser;
 private TextView address,notice;
 private ProgressBar progress;
 private android.window.OnBackInvokedCallback platformBack;
 private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
 private Button button(String title){
  Button b=new Button(this); b.setText(title);b.setAllCaps(false);b.setTextSize(12);b.setTextColor(Color.WHITE);
  b.setBackgroundTintList(ColorStateList.valueOf(0xff17312d));b.setMinimumWidth(0);b.setMinWidth(0);b.setPadding(dp(6),0,dp(6),0);return b;
 }
 @Override public void onCreate(Bundle state){
  super.onCreate(state);
  if(Build.VERSION.SDK_INT<28){openCompatible();finish();return;}
  if(!configured){WebView.setDataDirectorySuffix("tiktok");configured=true;}
  getWindow().setStatusBarColor(Color.BLACK);getWindow().setNavigationBarColor(Color.BLACK);
  LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setBackgroundColor(Color.BLACK);
  if(Build.VERSION.SDK_INT>=30){
    getWindow().setDecorFitsSystemWindows(false);
    root.setOnApplyWindowInsetsListener((v,ins)->{android.graphics.Insets bars=ins.getInsets(android.view.WindowInsets.Type.systemBars()|android.view.WindowInsets.Type.displayCutout());android.graphics.Insets ime=ins.getInsets(android.view.WindowInsets.Type.ime());root.setPadding(bars.left,bars.top,bars.right,Math.max(bars.bottom,ime.bottom));return ins;});
  }else root.setFitsSystemWindows(true);
  setContentView(root);root.requestApplyInsets();
  LinearLayout bar=new LinearLayout(this);bar.setGravity(Gravity.CENTER_VERTICAL);bar.setBackgroundColor(0xff101817);
  root.addView(bar,new LinearLayout.LayoutParams(-1,dp(48)));
  Button exit=button("‹ CortaLive");exit.setContentDescription("Voltar ao CortaLive");bar.addView(exit,new LinearLayout.LayoutParams(dp(92),-1));exit.setOnClickListener(v->finish());
  address=new TextView(this);address.setSingleLine(true);address.setEllipsize(android.text.TextUtils.TruncateAt.END);address.setTextColor(0xff9ee6d5);address.setTextSize(12);address.setText("tiktok.com");bar.addView(address,new LinearLayout.LayoutParams(0,-2,1));
  Button back=button("‹");back.setContentDescription("Página anterior");bar.addView(back,new LinearLayout.LayoutParams(dp(38),-1));back.setOnClickListener(v->handleBack());
  Button reload=button("↻");reload.setContentDescription("Recarregar");bar.addView(reload,new LinearLayout.LayoutParams(dp(38),-1));reload.setOnClickListener(v->{notice.setVisibility(View.GONE);if(browser.getUrl()==null)browser.loadUrl(TikTokNavigation.HOME);else browser.reload();});
  Button compatible=button("Compatível");compatible.setContentDescription("Abrir TikTok no modo compatível do navegador");bar.addView(compatible,new LinearLayout.LayoutParams(dp(83),-1));compatible.setOnClickListener(v->openCompatible());
  progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);progress.setMax(100);root.addView(progress,new LinearLayout.LayoutParams(-1,dp(2)));
  notice=new TextView(this);notice.setTextColor(0xfff0e5c2);notice.setBackgroundColor(0xff282317);notice.setPadding(dp(12),dp(7),dp(12),dp(7));notice.setTextSize(12);notice.setVisibility(View.GONE);root.addView(notice,new LinearLayout.LayoutParams(-1,-2));
  browser=new WebView(this);browser.setBackgroundColor(Color.BLACK);
  WebSettings s=browser.getSettings();
  s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);s.setAllowContentAccess(false);
  s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);s.setSafeBrowsingEnabled(true);
  s.setSupportMultipleWindows(false);s.setJavaScriptCanOpenWindowsAutomatically(false);s.setMediaPlaybackRequiresUserGesture(true);
  s.setUseWideViewPort(true);s.setLoadWithOverviewMode(true);
  CookieManager.getInstance().setAcceptCookie(true);
  CookieManager.getInstance().setAcceptThirdPartyCookies(browser,false);
  browser.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest req){
    String url=req.getUrl().toString();
    if(req.isForMainFrame()&&!TikTokNavigation.allowed(url)){hint("Este acesso exige o navegador. Use Compatível para entrar pelo site oficial.");return true;}
    return false;
   }
   @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest req){
    String url=req.getUrl().toString();
    if(req.isForMainFrame()?TikTokNavigation.allowed(url):TikTokNavigation.resource(url))return null;
    return new WebResourceResponse("text/plain","UTF-8",403,"Blocked",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
   }
   @Override public void onPageStarted(WebView w,String url,android.graphics.Bitmap icon){
    if(!TikTokNavigation.allowed(url)){w.stopLoading();hint("Endereço bloqueado. Use o site oficial.");return;}
    address.setText(Uri.parse(url).getHost());
   }
   @Override public void onPageFinished(WebView w,String url){if(TikTokNavigation.allowed(url))address.setText(Uri.parse(url).getHost());CookieManager.getInstance().flush();}
   @Override public void onReceivedError(WebView w,WebResourceRequest req,WebResourceError err){if(req.isForMainFrame())hint("Não carregou. Confira a internet ou toque em Compatível.");}
   @Override public void onReceivedHttpError(WebView w,WebResourceRequest req,WebResourceResponse response){if(req.isForMainFrame()&&response.getStatusCode()>=400)hint("O TikTok não aceitou este acesso. Tente Compatível.");}
  });
  browser.setWebChromeClient(new WebChromeClient(){@Override public void onProgressChanged(WebView w,int value){progress.setProgress(value);progress.setVisibility(value>=100?View.INVISIBLE:View.VISIBLE);}});
  root.addView(browser,new LinearLayout.LayoutParams(-1,0,1f));
  if(Build.VERSION.SDK_INT>=33){platformBack=this::handleBack;getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,platformBack);}
  if(state==null||browser.restoreState(state)==null)browser.loadUrl(TikTokNavigation.HOME);
 }
 private void hint(String s){if(notice!=null){notice.setText(s);notice.setVisibility(View.VISIBLE);}}
 private void openCompatible(){
  // User-initiated browser mode; no OAuth tokens or password fields pass through CortaLive.
  Intent tab=new Intent(Intent.ACTION_VIEW,Uri.parse(TikTokNavigation.HOME)).setPackage("com.android.chrome");
  Bundle extras=new Bundle();extras.putBinder("android.support.customtabs.extra.SESSION",null);tab.putExtras(extras);tab.putExtra("android.support.customtabs.extra.TITLE_VISIBILITY",1);
  try{startActivity(tab);}catch(ActivityNotFoundException e){Toast.makeText(this,"Chrome não está disponível.",Toast.LENGTH_LONG).show();}
 }
 private void handleBack(){
  if(browser!=null&&browser.canGoBack()){
   android.webkit.WebBackForwardList h=browser.copyBackForwardList();int i=h.getCurrentIndex()-1;
   if(i>=0&&h.getItemAtIndex(i)!=null&&TikTokNavigation.allowed(h.getItemAtIndex(i).getUrl())){browser.goBack();return;}
  }
  finish();
 }
 @Override public void onBackPressed(){handleBack();}
 @Override protected void onSaveInstanceState(Bundle b){super.onSaveInstanceState(b);if(browser!=null)browser.saveState(b);}
 @Override protected void onPause(){if(browser!=null){browser.onPause();CookieManager.getInstance().flush();}super.onPause();}
 @Override protected void onResume(){super.onResume();if(browser!=null)browser.onResume();}
 @Override protected void onDestroy(){if(Build.VERSION.SDK_INT>=33&&platformBack!=null)getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(platformBack);if(browser!=null){browser.stopLoading();android.view.ViewGroup p=(android.view.ViewGroup)browser.getParent();if(p!=null)p.removeView(browser);browser.destroy();browser=null;}super.onDestroy();}
}
