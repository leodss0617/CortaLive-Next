package br.com.cortalive.next;

import java.util.Locale;

/** Distinguish Android Photo Picker from the broader document chooser. */
final class StudioPicker {
 private StudioPicker(){}
 static final int MAX_GALLERY=20;
 static boolean gallery(String[] accepted){
  if(accepted==null)return false;
  boolean images=false,videos=false;
  for(String group:accepted){
   if(group==null)continue;
   for(String item:group.split(",")){
    switch(item.trim().toLowerCase(Locale.ROOT)){
     case "image/*":images=true;break;
     case "video/*":videos=true;break;
     case "":break;
     default:return false;
    }
   }
  }
  return images&&videos;
 }
 static boolean photoUri(String authority,String path){
  return "media".equals(authority)&&path!=null
    &&path.matches("/picker/[0-9]+/[A-Za-z0-9_.-]+/media/[^/]+")
    &&!path.contains("/../")&&!path.contains("/./")&&!path.endsWith("/..")&&!path.endsWith("/.");
 }
 static boolean mediaType(String type,boolean gallery){
  if(type==null)return false;
  return type.startsWith("video/")||type.equals("image/jpeg")||type.equals("image/png")||type.equals("image/webp")
     ||(!gallery&&(type.startsWith("audio/")||type.equals("application/ogg")||type.equals("application/octet-stream")));
 }
}
