package br.com.cortalive.next;

import android.app.Activity;
import android.os.Bundle;
import android.os.Build;
import android.content.Intent;
import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;
import android.graphics.Color;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;
import android.content.pm.ActivityInfo;
import android.widget.FrameLayout;
import android.webkit.WebSettings;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import android.provider.MediaStore;
import android.os.Environment;
import android.content.ContentValues;
import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.net.HttpURLConnection;

public class MainActivity extends Activity {
 private String server="";private WebView web;private LinearLayout root; private View customView; private WebChromeClient.CustomViewCallback fullScreenCallback; private int orientationBefore=ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;
 private final int bg=Color.rgb(9,17,30),accent=Color.rgb(16,214,161);
 private SharedPreferences prefs(){return getSharedPreferences("config",MODE_PRIVATE);}
 private TextView txt(String value,int size){TextView t=new TextView(this);t.setText(value);t.setTextSize(size);t.setTextColor(Color.WHITE);t.setPadding(18,18,18,18);return t;}
 @Override public void onCreate(Bundle b){super.onCreate(b);getWindow().setStatusBarColor(bg);getWindow().setNavigationBarColor(bg);server=prefs().getString("server","https://promo-democratic-fiscal-potential.trycloudflare.com");if(server.isEmpty())config();else dashboard();}
 private void setup(){
    root=new LinearLayout(this);
    root.setOrientation(1);
    root.setBackgroundColor(bg);
    setContentView(root);
    // Android 15 targetSdk 35 draws behind system bars; apply real safe insets.
    if(Build.VERSION.SDK_INT>=30){
      getWindow().setDecorFitsSystemWindows(false);
      root.setOnApplyWindowInsetsListener((v,insets)->{
        android.graphics.Insets bars=insets.getInsets(
          android.view.WindowInsets.Type.systemBars() | android.view.WindowInsets.Type.displayCutout());
        v.setPadding(bars.left,bars.top,bars.right,bars.bottom);
        return insets;
      });
      root.requestApplyInsets();
    } else {
      root.setFitsSystemWindows(true);
    }
  }
 private void config(){setup();root.addView(txt("▶ CortaLive Next",26));root.addView(txt("Conecte uma vez o endereço do computador ou servidor na nuvem. Depois, basta colar o link da live e iniciar.",15));EditText edit=new EditText(this);edit.setSingleLine(true);edit.setTextColor(Color.WHITE);edit.setHintTextColor(Color.LTGRAY);edit.setHint("http://IP-DO-PC:8766");edit.setText(server);edit.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);root.addView(edit);Button go=new Button(this);go.setText("Conectar");root.addView(go);go.setOnClickListener(v->{String s=edit.getText().toString().trim().replaceAll("/+$","");try{URL parsed=new URL(s);if(!parsed.getProtocol().equals("https")&&!parsed.getProtocol().equals("http"))throw new Exception();if(parsed.getHost().isEmpty())throw new Exception();server=s;prefs().edit().putString("server",s).apply();dashboard();}catch(Exception e){Toast.makeText(this,"Informe um endereço http ou https válido",Toast.LENGTH_LONG).show();}});root.addView(txt("Use HTTP somente na sua rede Wi-Fi confiável; para acesso pela internet use HTTPS e autenticação.",12));}
 private void dashboard(){setup();
 web=new WebView(this);web.setBackgroundColor(bg);web.getSettings().setJavaScriptEnabled(true);web.getSettings().setDomStorageEnabled(true);web.getSettings().setAllowFileAccess(false);web.getSettings().setAllowContentAccess(false);web.getSettings().setMediaPlaybackRequiresUserGesture(false);
 web.getSettings().setMixedContentMode(android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW);
 CookieManager.getInstance().setAcceptCookie(true);CookieManager.getInstance().setAcceptThirdPartyCookies(web,true);web.addJavascriptInterface(new Bridge(),"CortaLiveAndroid");
 web.setWebChromeClient(new WebChromeClient(){
  @Override public void onShowCustomView(View view,CustomViewCallback callback){
   if(customView!=null){callback.onCustomViewHidden();return;}
   customView=view;fullScreenCallback=callback;orientationBefore=getRequestedOrientation();
   FrameLayout decor=(FrameLayout)getWindow().getDecorView();
   decor.addView(view,new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.MATCH_PARENT));
   web.setVisibility(View.GONE);
   setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
  }
  @Override public void onHideCustomView(){
   if(customView==null)return;
   FrameLayout decor=(FrameLayout)getWindow().getDecorView();
   decor.removeView(customView);customView=null;
   web.setVisibility(View.VISIBLE);setRequestedOrientation(orientationBefore);
   if(fullScreenCallback!=null)fullScreenCallback.onCustomViewHidden();
   fullScreenCallback=null;
  }
 });web.setWebViewClient(new WebViewClient(){@Override public boolean shouldOverrideUrlLoading(WebView view,android.webkit.WebResourceRequest req){if(!req.isForMainFrame())return false;Uri uri=req.getUrl();Uri base=Uri.parse(server);if(uri.getHost()!=null && uri.getHost().equalsIgnoreCase(base.getHost()) && uri.getPort()==base.getPort())return false;startActivity(new Intent(Intent.ACTION_VIEW,uri));return true;}});
 root.addView(web,new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,0,1));web.loadUrl(server+"/"); }
 class Bridge {
  @JavascriptInterface public void openSettings(){runOnUiThread(()->config());}
  @JavascriptInterface public void setLandscape(boolean enabled){
    runOnUiThread(()->setRequestedOrientation(enabled?ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE:ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED));
  }
  @JavascriptInterface public void shareClip(String id){fetchClip(id,false);}
  @JavascriptInterface public void downloadClip(String id){fetchClip(id,true);}
 }
 private void fetchClip(String id,boolean download){if(id==null||!id.matches("[a-f0-9]{32}"))return;
  new Thread(()->{HttpURLConnection con=null;try{String path=server+"/api/clips/"+id+"/video";con=(HttpURLConnection)new URL(path).openConnection();con.setConnectTimeout(15000);con.setReadTimeout(60000);con.setRequestProperty("Cookie",CookieManager.getInstance().getCookie(server));if(con.getResponseCode()!=200)throw new Exception("Arquivo não disponível");
    int length=con.getContentLength();if(length>200000000)throw new Exception("Clipe ultrapassa 200 MB");File file=new File(getCacheDir(),id+".mp4");long copied=0;
    try(InputStream in=con.getInputStream();OutputStream out=new java.io.FileOutputStream(file)){byte[] buf=new byte[65536];int n;while((n=in.read(buf))!=-1){copied+=n;if(copied>200000000)throw new Exception("Clipe muito grande");out.write(buf,0,n);}}
    if(download){Uri dest;if(Build.VERSION.SDK_INT>=29){ContentValues cv=new ContentValues();cv.put(MediaStore.Downloads.DISPLAY_NAME,"CortaLive-"+id+".mp4");cv.put(MediaStore.Downloads.MIME_TYPE,"video/mp4");cv.put(MediaStore.Downloads.RELATIVE_PATH,Environment.DIRECTORY_DOWNLOADS);dest=getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,cv);if(dest==null)throw new Exception("Não foi possível abrir Downloads");try(InputStream in=new java.io.FileInputStream(file);OutputStream out=getContentResolver().openOutputStream(dest)){byte[] buf=new byte[65536];int n;while((n=in.read(buf))!=-1)out.write(buf,0,n);}}else{dest=Uri.fromFile(file);}runOnUiThread(()->Toast.makeText(this,"Vídeo salvo em Downloads",Toast.LENGTH_LONG).show());}
    else{Uri content=Uri.parse("content://br.com.cortalive.next.clips/"+id+".mp4");Intent send=new Intent(Intent.ACTION_SEND);send.setType("video/mp4");send.putExtra(Intent.EXTRA_STREAM,content);send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);runOnUiThread(()->startActivity(Intent.createChooser(send,"Compartilhar clipe")));}
  }catch(Exception ex){runOnUiThread(()->Toast.makeText(this,"Erro: "+ex.getMessage(),Toast.LENGTH_LONG).show());}finally{if(con!=null)con.disconnect();}}).start();
 }
 @Override public void onBackPressed(){
 if(customView!=null){web.getWebChromeClient().onHideCustomView();return;}
 if(web!=null&&web.canGoBack())web.goBack();else super.onBackPressed();
}
 @Override protected void onDestroy(){if(web!=null){web.destroy();web=null;}super.onDestroy();}
}
