package br.com.cortalive.next;

import android.app.Activity;
import android.os.Bundle;
import android.os.Build;
import android.os.Message;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

/** In-app GitHub Codespaces browser. No privileged JS bridge or app token. */
public final class CodespacesActivity extends Activity {
 private final String home="https://github.com/codespaces";
 private LinearLayout root;
 private FrameLayout container;
 private TextView location;
 private ProgressBar progress;
 private WebView main;
 private WebView popup;

 private int dp(int px){return (int)(px*getResources().getDisplayMetrics().density+0.5f);}
 private Button control(String title){
  Button b=new Button(this);b.setText(title);b.setAllCaps(false);
  b.setTextSize(12);b.setTextColor(Color.WHITE);
  b.setBackgroundTintList(android.content.res.ColorStateList.valueOf(0xff1c334b));
  return b;
 }
 @Override public void onCreate(Bundle state){
  super.onCreate(state);
  getWindow().setStatusBarColor(0xff071321);
  getWindow().setNavigationBarColor(0xff071321);
  root=new LinearLayout(this);root.setOrientation(1);root.setBackgroundColor(0xff071321);
  setContentView(root);
  if(Build.VERSION.SDK_INT>=30){
   getWindow().setDecorFitsSystemWindows(false);
   root.setOnApplyWindowInsetsListener((v,insets)->{
    android.graphics.Insets bars=insets.getInsets(android.view.WindowInsets.Type.systemBars()|android.view.WindowInsets.Type.displayCutout());
    v.setPadding(bars.left,bars.top,bars.right,bars.bottom);
    return insets;
   });
   root.requestApplyInsets();
  } else root.setFitsSystemWindows(true);

  LinearLayout toolbar=new LinearLayout(this);
  toolbar.setOrientation(LinearLayout.HORIZONTAL);
  toolbar.setBackgroundColor(0xff14283a);
  root.addView(toolbar,new LinearLayout.LayoutParams(-1,dp(52)));
  Button back=control("← CortaLive");
  toolbar.addView(back,new LinearLayout.LayoutParams(dp(112),-1));
  back.setOnClickListener(v->finish());
  location=new TextView(this);
  location.setText("GitHub Codespaces");location.setTextSize(13);location.setTextColor(0xffd7e4ef);
  location.setSingleLine(true);location.setEllipsize(android.text.TextUtils.TruncateAt.END);
  location.setGravity(android.view.Gravity.CENTER_VERTICAL);
  toolbar.addView(location,new LinearLayout.LayoutParams(0,-1,1f));
  Button reload=control("↻");toolbar.addView(reload,new LinearLayout.LayoutParams(dp(45),-1));
  reload.setOnClickListener(v->{WebView active=active();if(active!=null)active.reload();});
  Button external=control("Abrir ↗");toolbar.addView(external,new LinearLayout.LayoutParams(dp(83),-1));
  external.setOnClickListener(v->openInBrowser());

  progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
  progress.setMax(100);progress.setProgress(0);
  root.addView(progress,new LinearLayout.LayoutParams(-1,dp(3)));
  container=new FrameLayout(this);
  root.addView(container,new LinearLayout.LayoutParams(-1,0,1f));
  main=createWebView();
  container.addView(main,new FrameLayout.LayoutParams(-1,-1));
  String requested=getIntent().getStringExtra("url");
  Uri target=requested==null?null:Uri.parse(requested);
  String host=target==null?"":target.getHost();
  boolean githubHost=host!=null&&(host.equalsIgnoreCase("github.com")||host.equalsIgnoreCase("github.dev")||host.toLowerCase(java.util.Locale.ROOT).endsWith(".github.dev"));
  main.loadUrl(githubHost&&isHttps(target)?requested:home);
 }
 private WebView active(){return popup!=null?popup:main;}
 private boolean isHttps(Uri uri){return uri!=null&&"https".equalsIgnoreCase(uri.getScheme());}
 private void openInBrowser(){
  WebView w=active();String url=w!=null?w.getUrl():null;
  if(url==null||!url.startsWith("https://"))url=home;
  try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(url)));}
  catch(Exception e){android.widget.Toast.makeText(this,"Navegador indisponível",android.widget.Toast.LENGTH_SHORT).show();}
 }
 private WebView createWebView(){
  WebView w=new WebView(this);w.setBackgroundColor(0xff0d1117);
  WebSettings s=w.getSettings();
  s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setSupportMultipleWindows(true);
  s.setJavaScriptCanOpenWindowsAutomatically(false);
  s.setAllowFileAccess(false);s.setAllowContentAccess(false);
  s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
  s.setLoadWithOverviewMode(true);s.setUseWideViewPort(true);
  s.setBuiltInZoomControls(true);s.setDisplayZoomControls(false);
  if(Build.VERSION.SDK_INT>=26)s.setSafeBrowsingEnabled(true);
  CookieManager.getInstance().setAcceptCookie(true);
  CookieManager.getInstance().setAcceptThirdPartyCookies(w,true);
  w.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest request){
    if(!request.isForMainFrame())return false;
    Uri uri=request.getUrl();
    if(isHttps(uri))return false;
    // Never load file://, javascript: or arbitrary local schemes in the editor.
    if("intent".equalsIgnoreCase(uri.getScheme()))return true;
    return true;
   }
   @Override public void onPageStarted(WebView view,String url,android.graphics.Bitmap icon){
    if(view==active())location.setText(Uri.parse(url).getHost());
   }
   @Override public void onPageFinished(WebView view,String url){
    if(view==active())location.setText(Uri.parse(url).getHost());
    CookieManager.getInstance().flush();
   }
  });
  w.setWebChromeClient(new WebChromeClient(){
   @Override public void onProgressChanged(WebView view,int value){
    if(view==active()){progress.setProgress(value);progress.setVisibility(value>=100?View.INVISIBLE:View.VISIBLE);}
   }
   @Override public boolean onCreateWindow(WebView view,boolean dialog,boolean gesture,Message result){
    if(!gesture||popup!=null)return false;
    WebView child=createWebView();
    popup=child;
    container.addView(child,new FrameLayout.LayoutParams(-1,-1));
    WebView.WebViewTransport transport=(WebView.WebViewTransport)result.obj;
    transport.setWebView(child);result.sendToTarget();
    return true;
   }
   @Override public void onCloseWindow(WebView window){
    if(window==popup)closePopup();
   }
  });
  return w;
 }
 private void closePopup(){
  WebView old=popup;popup=null;
  if(old!=null){container.removeView(old);old.stopLoading();old.destroy();}
  if(main!=null&&main.getUrl()!=null)location.setText(Uri.parse(main.getUrl()).getHost());
 }
 @Override public void onBackPressed(){
  WebView a=active();
  if(a!=null&&a.canGoBack()){a.goBack();return;}
  if(popup!=null){closePopup();return;}
  finish();
 }
 @Override public void onDestroy(){
  closePopup();
  if(main!=null){container.removeView(main);main.stopLoading();main.destroy();main=null;}
  super.onDestroy();
 }
}
