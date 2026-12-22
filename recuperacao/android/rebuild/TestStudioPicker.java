package br.com.cortalive.next;
public class TestStudioPicker {
 private static void assertValue(boolean want, boolean got) { if(want!=got) throw new AssertionError(want+" != "+got); }
 public static void main(String[] args) {
  assertValue(true,StudioPicker.gallery(new String[]{"image/*","video/*"}));
  assertValue(true,StudioPicker.gallery(new String[]{" video/*, IMAGE/* "}));
  assertValue(false,StudioPicker.gallery(new String[]{"video/*","image/jpeg","image/png","image/webp","audio/*"}));
  assertValue(false,StudioPicker.gallery(new String[]{"image/*","video/*","audio/*"}));
  assertValue(false,StudioPicker.gallery(new String[]{"image/*","video/*","*/*"}));
  assertValue(false,StudioPicker.gallery(new String[]{"image/*"}));
  assertValue(false,StudioPicker.gallery(null));
  assertValue(true,StudioPicker.photoUri("media","/picker/0/com.android.providers.media.photopicker/media/37"));
  assertValue(false,StudioPicker.photoUri("evil","/picker/0/com.android.providers.media.photopicker/media/37"));
  assertValue(false,StudioPicker.photoUri("media","/external/images/media/37"));
  assertValue(false,StudioPicker.photoUri("media","/picker/../external/images/media/37"));
  assertValue(true,StudioPicker.mediaType("video/mp4",true));
  assertValue(true,StudioPicker.mediaType("image/jpeg",true));
  assertValue(false,StudioPicker.mediaType("audio/mpeg",true));
  assertValue(false,StudioPicker.mediaType("application/octet-stream",true));
  assertValue(true,StudioPicker.mediaType("audio/mpeg",false));
  System.out.println("15 photo picker routing/URI/MIME checks passed");
 }
}
