// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the patched firmware branches with host-side console and boot services.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <ctype.h>
#include <stdbool.h>
#include <stdint.h>
#undef NULL
#include <Uefi.h>
#include <Protocol/HiiConfigAccess.h>
#include <Protocol/SimpleTextIn.h>
#include <Protocol/SimpleTextOut.h>
#include "../../uefi/core/Protocol/PianoProductRuntime.h"
#define ASSERT(x) assert(x)
#define ASSERT_EFI_ERROR(x) assert(!EFI_ERROR(x))
#define DEBUG_CODE(x) do{x}while(0)
#define REPORT_STATUS_CODE(a,b) do{}while(0)
#define DEBUG(x) do{}while(0)
#define EFI_PROGRESS_CODE 0
#define BROWSER_ACTION_NONE 0
#define BROWSER_ACTION_FORM_EXIT 1
#define UI_ACTION_REFRESH_FORM 1
#define UI_ACTION_EXIT 2
#define SystemLevel 3
#define CfReadKey 1
#define CfScreenOperation 2
#define CfExit 3
#define UiNoOperation 0
#define PcdShellPageBreakDefault 0
#define STR_SHELL_CURDIR 0
#define STR_SHELL_SHELL 0
#define STR_GEN_TOO_MANY 0
#define STR_GEN_PROBLEM 0
#define EFI_OS_INDICATIONS_SUPPORT_VARIABLE_NAME L"OsIndicationsSupported"
#define EFI_OS_INDICATIONS_VARIABLE_NAME L"OsIndications"

EFI_BOOT_SERVICES *gBS;
EFI_SYSTEM_TABLE *gST;
EFI_RUNTIME_SERVICES *gRT;
EFI_HANDLE gImageHandle;
static EFI_BOOT_SERVICES bs;
static EFI_SYSTEM_TABLE st;
static EFI_RUNTIME_SERVICES rt;
static EFI_SIMPLE_TEXT_INPUT_PROTOCOL input;
static EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL output;
static EFI_SIMPLE_TEXT_OUTPUT_MODE output_mode;
static BOOLEAN pending,enabled,key_ready,remote_on_wait=TRUE,allow_native_reset,request_failure;
static UINTN pumps,waits,reads,allocated,freed,event_close,commands,buffer_restores;
static UINTN front_init,front_free,reset_reminders,callbacks,discards,package_unreg;
static UINTN env_cleanup,param_cleanup,logger_cleanup,cwd_cleanup,envlist_cleanup;
static UINTN processed_input,checked_config;
static UINTN reboot_requests,native_resets,config_saves,reboot_warnings,navigation_requests,navigation_action,gui_exits,legacy_boots,efi_boots,entry_count;
static UINTN reset_option,reset_packages;
static UINTN continue_requests,message_errors;
static UINT32 reset_target;
static VOID *display_buffer;
static UINT32 action;
static UINT64 timeout_value;
static VOID *allocations[128];
static VOID *AllocateZeroPool(UINTN n){for(UINTN i=0;i<128;++i)if(!allocations[i]){VOID *p=calloc(1,n);assert(p);allocations[i]=p;++allocated;return p;}abort();}
static VOID FreePool(VOID *p){assert(p);for(UINTN i=0;i<128;++i)if(allocations[i]==p){free(p);allocations[i]=NULL;++freed;return;}abort();}
static VOID ZeroMem(VOID *p,UINTN n){memset(p,0,n);}
static UINTN StrLen(CONST CHAR16 *s){UINTN n=0;while(s[n])++n;return n;}
static VOID StrCpyS(CHAR16 *a,UINTN n,CONST CHAR16 *b){assert(n>StrLen(b));do{*a++=*b;}while(*b++);}
static EFI_STATUS PianoProductPumpApplication(UINT32 r,UINTN b){assert(r==PIANO_PRODUCT_PUMP_APP&&b==1000);++pumps;return enabled?EFI_SUCCESS:EFI_UNSUPPORTED;}
static BOOLEAN PianoProductUiReturnRequested(VOID){return enabled&&pending;}
static EFI_STATUS EFIAPI Wait(UINTN n,EFI_EVENT *events,UINTN *index){assert(n&&events&&index);++waits;if(enabled&&remote_on_wait){pending=TRUE;return EFI_ABORTED;}*index=0;key_ready=TRUE;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Create(UINT32 t,EFI_TPL tpl,EFI_EVENT_NOTIFY fn,VOID *ctx,EFI_EVENT *out){assert(t==EVT_TIMER&&tpl==0);*out=(VOID *)7;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI SetTimer(EFI_EVENT e,EFI_TIMER_DELAY t,UINT64 delay){assert(e==(VOID *)7&&t==TimerRelative&&delay==timeout_value);return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Close(EFI_EVENT e){assert(e);++event_close;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI KeyRead(EFI_SIMPLE_TEXT_INPUT_PROTOCOL *self,EFI_INPUT_KEY *key){assert(self==&input&&key);++reads;if(!key_ready)return EFI_NOT_READY;*key=(EFI_INPUT_KEY){.UnicodeChar=CHAR_CARRIAGE_RETURN};key_ready=FALSE;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Query(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *self,UINTN mode,UINTN *col,UINTN *row){*col=80;*row=25;return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Cursor(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *self,UINTN c,UINTN r){return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Attribute(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *self,UINTN v){return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Check(EFI_EVENT e){return EFI_SUCCESS;}
static EFI_STATUS EFIAPI Locate(EFI_GUID *g,VOID *r,VOID **p){*p=NULL;return EFI_NOT_FOUND;}
typedef enum{UIEventNone,UIEventKey,UIEventTimeOut,UIEventDriver,UIEventReturnCore}UI_EVENT_TYPE;
static struct{EFI_EVENT FormRefreshEvent;} form;
static typeof(form)*gFormData=&form;
static UINT64 FormExitTimeout(VOID *f){return timeout_value;}
static struct{UINT32 Action;} user;
static typeof(user)*gUserInput=&user;
static BOOLEAN gMisMatch;
static VOID InitializeListHead(LIST_ENTRY *l){l->ForwardLink=l->BackLink=l;}
static BOOLEAN IsListEmpty(CONST LIST_ENTRY *l){return l->ForwardLink==l;}
static LIST_ENTRY *GetFirstNode(CONST LIST_ENTRY *l){return l->ForwardLink;}
static LIST_ENTRY *GetNextNode(CONST LIST_ENTRY *l,CONST LIST_ENTRY *n){return n->ForwardLink;}
static BOOLEAN IsNull(CONST LIST_ENTRY *l,CONST LIST_ENTRY *n){return l==n;}
static VOID RemoveEntryList(LIST_ENTRY *n){n->ForwardLink->BackLink=n->BackLink;n->BackLink->ForwardLink=n->ForwardLink;}

typedef struct {LIST_ENTRY Link;} BUFFER_LIST;
typedef struct {LIST_ENTRY Link;} SPLIT_LIST;
typedef VOID EFI_SHELL_FILE_INFO;
typedef struct {
  CONST CHAR16 *(*GetEnv)(CONST CHAR16 *);
  EFI_STATUS (*ReadFile)(VOID *,UINTN *,VOID *);
  EFI_STATUS (*FreeFileList)(EFI_SHELL_FILE_INFO **);
  BOOLEAN (*IsRootShell)(VOID);
  EFI_EVENT ExecutionBreak;
} MOCK_SHELL_PROTOCOL;
static struct{
  MOCK_SHELL_PROTOCOL *NewEfiShellProtocol;
  struct{VOID *StdIn;}*NewShellParametersProtocol;
  EFI_EVENT UserBreakTimer;
  VOID *ImageDevPath,*FileDevPath;
  struct{CHAR16 *FileName,*FileOptions;}ShellInitSettings;
  struct{BUFFER_LIST CommandHistory;}ViewingSettings;
  BUFFER_LIST BufferToFreeList,SplitList;
  struct{BOOLEAN Enabled;UINTN RowCounter;}*ConsoleInfo;
  BOOLEAN PageBreakEnabled;
  EFI_HII_HANDLE HiiHandle;
}ShellInfoObject;
static CONST CHAR16*Env(CONST CHAR16 *n){return L"fs0:";}
static BOOLEAN RootShell(VOID){return TRUE;}
static VOID SaveBufferList(LIST_ENTRY *l){InitializeListHead(l);}
static VOID RestoreBufferList(LIST_ENTRY *l){++buffer_restores;}
static VOID ShellPrintHiiDefaultEx(UINTN token,EFI_HII_HANDLE h,...){ }
static EFI_STATUS RunCommand(CHAR16 *line){++commands;return EFI_SUCCESS;}
static VOID FreeBufferList(BUFFER_LIST *list){InitializeListHead(&list->Link);}
static VOID CleanUpShellParametersProtocol(VOID *p){++param_cleanup;FreePool(p);}
static VOID InternalEfiShellSetEnv(CONST CHAR16 *n,VOID *v,BOOLEAN b){++cwd_cleanup;}
static VOID CleanUpShellEnvironment(VOID *p){++env_cleanup;FreePool(p);}
static VOID HiiRemovePackages(EFI_HII_HANDLE h){FreePool(h);}
static VOID ConsoleLoggerUninstall(VOID *p){++logger_cleanup;}
static VOID ShellFreeEnvVarList(VOID){++envlist_cleanup;}
static BOOLEAN ShellCommandGetExit(VOID){return FALSE;}
static UINT64 ShellCommandGetExitCode(VOID){abort();}
static EFI_STATUS FreeTab(EFI_SHELL_FILE_INFO **l){FreePool(*l);*l=NULL;return EFI_SUCCESS;}

typedef struct{VOID *FormSet,*Form;UINT32 Action;VOID *Statement;EFI_HANDLE Handle;EFI_GUID FormSetGuid;UINT16 FormId;}UI_MENU_SELECTION;
static EFI_HANDLE mCurrentHiiHandle;
static EFI_GUID mCurrentFormSetGuid,gZeroGuid,gEfiBootLogoProtocolGuid;
static UINT16 mCurrentFormId;
static BOOLEAN gExitRequired;
static BOOLEAN CompareGuid(EFI_GUID *a,EFI_GUID *b){return !memcmp(a,b,sizeof(*a));}
static VOID CopyGuid(EFI_GUID *a,EFI_GUID *b){memcpy(a,b,sizeof(*a));}
static EFI_STATUS DiscardForm(VOID *fs,VOID *f,UINTN scope){assert(scope==SystemLevel);++discards;return EFI_SUCCESS;}
static EFI_STATUS ProcessCallBackFunction(VOID *sel,VOID *fs,VOID *f,VOID *q,UINT32 which,BOOLEAN save){assert(which==EFI_BROWSER_ACTION_FORM_CLOSE&&!save);++callbacks;return EFI_SUCCESS;}
static EFI_STATUS Unregister(VOID *self,VOID *handle){assert(handle==(VOID *)2);++package_unreg;return EFI_SUCCESS;}
static struct{EFI_STATUS(*UnregisterPackageNotify)(VOID *,VOID *);}database={Unregister};
static typeof(database)*mHiiDatabase=&database;
static EFI_STATUS ActualMenu(VOID);
static EFI_STATUS DisplayForm(VOID){return ActualMenu();}
static EFI_STATUS ActualBrowserClose(UI_MENU_SELECTION *Selection);
typedef struct {struct{VOID *Buffer;}CurrentValue;}MOCK_STATEMENT;
typedef struct{MOCK_STATEMENT *SelectedStatement;struct{VOID *Buffer;UINTN BufferLen;}InputValue;}USER_INPUT;
static UI_MENU_SELECTION selection;
static UI_MENU_SELECTION *gCurrentSelection=&selection;
static VOID FreeDisplayFormData(VOID){if(display_buffer){FreePool(display_buffer);display_buffer=NULL;}}
static VOID CheckConfigAccess(VOID *fs){++checked_config;}
static EFI_STATUS ProcessUserInput(USER_INPUT *u){++processed_input;return EFI_SUCCESS;}
typedef struct MOCK_BOOT_LOGO{EFI_STATUS(*SetBootLogo)(VOID *,VOID *,UINTN,UINTN,UINTN,UINTN);}EFI_BOOT_LOGO_PROTOCOL;
static VOID EfiBootManagerConnectAll(VOID){}
static VOID EfiBootManagerRefreshAllBootOption(VOID){}
static VOID InitializeFrontPage(VOID){++front_init;}
static EFI_STATUS CallFrontPage(VOID){UI_MENU_SELECTION sel={.Action=UI_ACTION_REFRESH_FORM};return ActualBrowserClose(&sel);}
static VOID FreeFrontPage(VOID){++front_free;}
static UINT8 gCurrentLanguageIndex;
static EFI_STATUS LanguageChangeHandler(EFI_IFR_TYPE_VALUE *Value){abort();}
static BOOLEAN IsResetRequired(VOID){return TRUE;}
VOID EFIAPI SetupResetReminder(VOID);
static VOID CreatePopUp(UINTN attr, EFI_INPUT_KEY *Key, ...) {
  EFI_STATUS Status;
  UINTN EventIndex;

  ++reset_reminders;
#include "PopupWait.inc"
}
static VOID EFIAPI ResetSystem(EFI_RESET_TYPE Type,EFI_STATUS Status,UINTN Bytes,VOID *Data){assert(allow_native_reset&&!enabled);++native_resets;}
static BOOLEAN PianoProductRebootManaged(VOID){return enabled;}
typedef struct {UINTN OptionNumber;BOOLEAN Hidden;} EFI_BOOT_MANAGER_LOAD_OPTION;
static UINTN picker_selections,selected_boot_number;
static BOOLEAN IgnoreBootOption(EFI_BOOT_MANAGER_LOAD_OPTION *Option){return Option->Hidden;}
static EFI_STATUS PianoProductSelectBootOption(UINT16 Number){
  ++picker_selections;selected_boot_number=Number;pending=TRUE;return EFI_SUCCESS;
}
static VOID EfiBootManagerBoot(EFI_BOOT_MANAGER_LOAD_OPTION *Option){
  ++legacy_boots;selected_boot_number=Option->OptionNumber;
}
#define MAX_CHAR 480
#define LoadOptionTypeBoot 0
static EFI_GUID gEdkiiFormBrowserEx2ProtocolGuid;
typedef struct{BOOLEAN (*IsResetRequired)(VOID);}EDKII_FORM_BROWSER_EXTENSION2_PROTOCOL;
static EFI_STATUS EFIAPI LocateBrowser(EFI_GUID *guid,VOID *registration,VOID **protocol){
  static EDKII_FORM_BROWSER_EXTENSION2_PROTOCOL browser={IsResetRequired};
  assert(guid==&gEdkiiFormBrowserEx2ProtocolGuid);
  *protocol=&browser;return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI Clear(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *self){return EFI_SUCCESS;}
static VOID BmmSetConsoleMode(BOOLEAN mode){}
static CHAR16 *ExtractFileNameFromDevicePath(EFI_DEVICE_PATH_PROTOCOL *path){return AllocateZeroPool(10);}
static EFI_STATUS EfiBootManagerInitializeLoadOption(EFI_BOOT_MANAGER_LOAD_OPTION *option,UINTN number,...){
  option->OptionNumber=number;return EFI_SUCCESS;
}
static UINTN options_freed;
static VOID EfiBootManagerFreeLoadOption(EFI_BOOT_MANAGER_LOAD_OPTION *option){++options_freed;}
static EFI_STATUS PianoProductRequestReboot(VOID){++reboot_requests;if(!enabled)return EFI_UNSUPPORTED;if(request_failure)return EFI_ACCESS_DENIED;pending=TRUE;return EFI_SUCCESS;}
static EFI_STATUS PianoProductRequestReset(UINT32 target){reset_target=target;return PianoProductRequestReboot();}
static EFI_STATUS PianoProductRequestContinue(VOID){++continue_requests;if(!enabled)return EFI_UNSUPPORTED;if(request_failure)return EFI_ACCESS_DENIED;pending=TRUE;return EFI_SUCCESS;}
static VOID msgbox_alert(CONST char *message,...){
  assert(!strcmp(message,"Failed to start the selected system.")||
    !strcmp(message,reset_target==PIANO_PRODUCT_RESET_SHUTDOWN?
      "Power off failed, please try again.":"Restart failed, please try again."));
  ++message_errors;
}
#define MAX_STRING_LEN 100
#define ERET(e) do{errno=(e);return -1;}while(0)
enum reboot_cmd{REBOOT_HALT,REBOOT_POWEROFF,REBOOT_RESTART,REBOOT_COLD,REBOOT_WARM,REBOOT_RECOVERY,REBOOT_FASTBOOT,REBOOT_EDL,REBOOT_DATA};
enum{BOOT_REBOOT,BOOT_HALT,BOOT_POWEROFF,BOOT_EXIT,BOOT_SIMPLE_INIT,BOOT_EFI};
typedef struct{UINTN mode;CHAR8 key[256],ident[64],desc[256];bool save,replace,show,enabled;}boot_config;
static int AsciiStriCmp(CONST char *a,CONST char *b){while(*a&&*b&&tolower((unsigned char)*a)==tolower((unsigned char)*b)){++a;++b;}return tolower((unsigned char)*a)-tolower((unsigned char)*b);}
static UINTN AsciiStrLen(CONST char *s){return strlen(s);}
static char *confd_get_string_base(CONST char *key,CONST char *item,VOID *fallback){
  return *key&&!strcmp(item,"arg")?strdup(key):NULL;
}
static VOID confd_save_file(VOID *path){++config_saves;}
static VOID tlog_warn(CONST char *message){++reboot_warnings;}
static EFI_STATUS PianoProductRequestNavigation(UINT32 a){assert((a>=1&&a<=3)||a==PIANO_PRODUCT_ACTION_REQUEST_BOOT_STABLE);++navigation_requests;navigation_action=a;if(request_failure)return EFI_ACCESS_DENIED;pending=TRUE;return EFI_SUCCESS;}
static struct initial_cfg{bool valid;boot_config cfg;VOID *args;}initial_cfgs[]={{.valid=false}};
static boot_config created_entries[4];
static int boot_create_config(boot_config *cfg,VOID *data){assert(entry_count<4);created_entries[entry_count++]=*cfg;return 0;}
static VOID gui_splash_set_text(bool b,CONST char *text){}
static VOID boot_scan_efi(VOID){}
static VOID load_uefi_boot(VOID){}
#define _(text) (text)
#define TYPE_STRING 1
#define BOOT_DEFAULT "simple-init"
#define BOOT_SECOND "simple-init"
static UINTN confd_get_type(CONST char *name){return TYPE_STRING;}
static VOID confd_set_string(CONST char *name,CONST char *value){}
static VOID confd_set_save(CONST char *name,bool save){}
static VOID tlog_notice(CONST char *format,...){ }
static char target_boot_name[256];
struct bootmenu_item{boot_config cfg;};
typedef struct{void *user_data;}lv_event_t;
typedef struct lv_timer{void (*callback)(struct lv_timer *);void *user_data;}lv_timer_t;
typedef struct{bool hidden;int seconds;}lv_obj_t;
struct bootmenu{
  struct bootmenu_item *selected;
  lv_timer_t *auto_boot;
  lv_obj_t *time;
  bool anim,anim_done,auto_boot_started;
  int timeout;
  uint32_t auto_boot_at;
};
static bool bootmenu_chdir(struct bootmenu_item *bi){return false;}
static int run_boot_efi(boot_config *boot){(VOID)boot;++efi_boots;return request_failure?-1:0;}
static int after_exit(VOID *arg){++legacy_boots;return 0;}
static VOID gui_run_and_exit(int (*callback)(VOID *)){if(callback){callback(NULL);}else ++gui_exits;}
static VOID piano_bootmenu_enter(VOID *arg){}
static VOID lv_async_call(VOID(*fn)(VOID *),VOID *arg){fn(arg);}
static bool countdown_idle;
static uint32_t countdown_tick;
static lv_timer_t countdown_timer;
static bool piano_product_gui_autoboot_tick(uint32_t *milliseconds){*milliseconds=countdown_tick;return countdown_idle;}
static lv_timer_t *lv_timer_create(void (*callback)(lv_timer_t *),uint32_t delay,void *data){
  assert(delay==100&&!countdown_timer.callback);countdown_timer=(lv_timer_t){callback,data};return &countdown_timer;
}
static void lv_timer_del(lv_timer_t *timer){assert(timer==&countdown_timer&&timer->callback);timer->callback=NULL;}
static void lv_obj_set_hidden(lv_obj_t *label,bool hidden){label->hidden=hidden;}
static void lv_label_set_text_fmt(lv_obj_t *label,const char *fmt,int seconds){assert(!strcmp(fmt,"Auto boot in %d seconds"));label->seconds=seconds;}
static void lv_disp_trig_activity(void *display){assert(!display);}
typedef UINTN SHELL_STATUS;
enum{SHELL_SUCCESS,SHELL_INVALID_PARAMETER,SHELL_UNSUPPORTED,SHELL_DEVICE_ERROR};
enum{TypeValue,TypeFlag,TypeMax};
typedef struct{CONST CHAR16 *Name;UINTN Type;}SHELL_PARAM_ITEM;
static EFI_HII_HANDLE gShellLevel2HiiHandle;
static BOOLEAN ShellCommandLineGetFlag(LIST_ENTRY *p,CONST CHAR16 *flag){return (reset_option==1&&flag[1]==L'w')||(reset_option==2&&flag[1]==L's')||(reset_option==3&&flag[1]==L'f');}
static CONST CHAR16 *ShellCommandLineGetRawValue(LIST_ENTRY *p,UINTN n){return NULL;}
static CONST CHAR16 *ShellCommandLineGetValue(LIST_ENTRY *p,CONST CHAR16 *flag){return reset_option==4&&flag[1]==L'c'?L"unsupported-data":NULL;}
static UINTN StrSize(CONST CHAR16 *text){return (StrLen(text)+1)*sizeof(CHAR16);}
static VOID ShellPrintDefaultEx(CONST CHAR16 *text,...){ }
static EFI_STATUS ShellInitialize(VOID){return EFI_SUCCESS;}
static EFI_STATUS ShellCommandLineParse(CONST SHELL_PARAM_ITEM *items,LIST_ENTRY **p,CHAR16 **problem,BOOLEAN b){*p=AllocateZeroPool(sizeof(**p));*problem=NULL;return EFI_SUCCESS;}
static VOID ShellCommandLineFreeVarList(LIST_ENTRY *p){++reset_packages;FreePool(p);}
static EFI_GUID gEfiGlobalVariableGuid;

#include "PianoActualProductUi.h"

static EFI_STATUS ActualConsoleRead(VOID *Unused, UINTN *BufferSize, VOID *Buffer) {
  CHAR16 *CurrentString = Buffer;
  UINTN MaxStr = *BufferSize / sizeof(CHAR16), StringLen = 0, EventIndex = 0;
  EFI_INPUT_KEY Key;
  EFI_STATUS Status = EFI_SUCCESS;
  EFI_SHELL_FILE_INFO *TabCompleteList = AllocateZeroPool(8);

  // Stop before the line editor handles the key, but keep the shell's cleanup path.
  do {
#include "ShellReadKey.inc"
    break;
  } while (TRUE);
#include "ShellReadCleanup.inc"
}

static EFI_STATUS ActualShellCleanup(VOID) {
  EFI_STATUS Status = EFI_ABORTED;
  SPLIT_LIST *Split;
#include "ShellCleanup.inc"
}

static EFI_STATUS ActualMenu(VOID) {
  UINTN ControlFlag = CfReadKey;
  EFI_STATUS Status;
  UI_EVENT_TYPE EventType = UIEventNone;
  EFI_INPUT_KEY Key;
  CHAR16 *HelpString = AllocateZeroPool(8);
  CHAR16 *HelpHeaderString = AllocateZeroPool(8);
  CHAR16 *HelpBottomString = AllocateZeroPool(8);

  for (;;) {
    switch (ControlFlag) {
#include "CfReadKey.inc"
      return EFI_NOT_READY;
#include "CfExit.inc"
    default:
      abort();
    }
  }
}

static EFI_STATUS ActualBrowserClose(UI_MENU_SELECTION *Selection) {
  EFI_STATUS Status;
  VOID *ConfigAccess = (VOID *)1;
  VOID *NotifyHandle = (VOID *)2;
#include "BrowserClose.inc"
}

static EFI_STATUS ActualInputBranch(USER_INPUT UserInput) {
  EFI_STATUS Status;
#include "BrowserInput.inc"
}

static MOCK_SHELL_PROTOCOL template={Env,ActualConsoleRead,FreeTab,RootShell,(VOID *)9};
static VOID reset(BOOLEAN on){
  assert(allocated==freed);enabled=on;pending=key_ready=FALSE;timeout_value=100;
  pumps=waits=reads=event_close=commands=buffer_restores=0;
  front_init=front_free=reset_reminders=callbacks=discards=package_unreg=0;
  env_cleanup=param_cleanup=logger_cleanup=cwd_cleanup=envlist_cleanup=0;
  processed_input=checked_config=0;display_buffer=NULL;
  remote_on_wait=TRUE;allow_native_reset=request_failure=FALSE;reboot_requests=native_resets=config_saves=reboot_warnings=0;
  navigation_requests=navigation_action=gui_exits=legacy_boots=efi_boots=entry_count=0;
  picker_selections=selected_boot_number=0;
  reset_option=reset_packages=0;
  continue_requests=message_errors=0;
  reset_target=0;
  ZeroMem(&ShellInfoObject,sizeof(ShellInfoObject));
  ShellInfoObject.NewEfiShellProtocol=&template;
  InitializeListHead(&ShellInfoObject.ViewingSettings.CommandHistory.Link);
  InitializeListHead(&ShellInfoObject.BufferToFreeList.Link);InitializeListHead(&ShellInfoObject.SplitList.Link);
  user.Action=55;gMisMatch=FALSE;gExitRequired=FALSE;
}
static VOID test_setup_reboot(VOID){
  EFI_IFR_TYPE_VALUE value={0};
  EFI_BROWSER_ACTION_REQUEST request=EFI_BROWSER_ACTION_REQUEST_NONE;
  EFI_STATUS status;
  reset(TRUE);
  assert(UiSupportLibCallbackHandler(NULL,EFI_BROWSER_ACTION_CHANGING,FRONT_PAGE_KEY_RESET,0,&value,&request,&status));
  assert(status==EFI_UNSUPPORTED&&request==EFI_BROWSER_ACTION_REQUEST_NONE&&!reboot_requests);
  assert(UiSupportLibCallbackHandler(NULL,EFI_BROWSER_ACTION_CHANGED,FRONT_PAGE_KEY_RESET,0,&value,&request,&status));
  assert(status==EFI_SUCCESS&&request==EFI_BROWSER_ACTION_REQUEST_EXIT&&pending&&reboot_requests==1&&!native_resets);
  request=EFI_BROWSER_ACTION_REQUEST_NONE;
  assert(UiSupportLibCallbackHandler(NULL,EFI_BROWSER_ACTION_CHANGED,FRONT_PAGE_KEY_RESET,0,&value,&request,&status));
  assert(request==EFI_BROWSER_ACTION_REQUEST_EXIT&&pending&&reboot_requests==1&&!native_resets);
  reset(TRUE);request_failure=TRUE;
  request=EFI_BROWSER_ACTION_REQUEST_NONE;
  assert(UiSupportLibCallbackHandler(NULL,EFI_BROWSER_ACTION_CHANGED,FRONT_PAGE_KEY_RESET,0,&value,&request,&status));
  assert(status==EFI_ACCESS_DENIED&&request==EFI_BROWSER_ACTION_REQUEST_NONE&&!pending&&reboot_requests==1&&!native_resets);
  reset(FALSE);allow_native_reset=TRUE;
  assert(UiSupportLibCallbackHandler(NULL,EFI_BROWSER_ACTION_CHANGED,FRONT_PAGE_KEY_RESET,0,&value,&request,&status));
  assert(status==EFI_UNSUPPORTED&&request==EFI_BROWSER_ACTION_REQUEST_NONE&&native_resets==1&&!reboot_requests);

  reset(TRUE);remote_on_wait=FALSE;
  output.ClearScreen=Clear;
  assert(!BootFromFile(NULL)&&legacy_boots==1&&options_freed==1&&allocated==freed);
  bs.LocateProtocol=LocateBrowser;
  reset(TRUE);remote_on_wait=FALSE;
  assert(BootFromFile(NULL)&&reboot_requests==1&&!legacy_boots&&options_freed==2&&allocated==freed);
  reset(TRUE);remote_on_wait=FALSE;request_failure=TRUE;
  assert(!BootFromFile(NULL)&&reboot_requests==1&&!legacy_boots&&options_freed==3&&allocated==freed);
  reset(TRUE);
  assert(BootFromFile(NULL)&&pending&&!reboot_requests&&!legacy_boots&&options_freed==4&&allocated==freed);
  bs.LocateProtocol=Locate;
}
static VOID test_power_menu(VOID){
  static const struct {UINTN mode;const char *arg;UINT32 target;} cases[]={
    {BOOT_POWEROFF,"",PIANO_PRODUCT_RESET_SHUTDOWN},
    {BOOT_HALT,"",PIANO_PRODUCT_RESET_SHUTDOWN},
    {BOOT_REBOOT,"",PIANO_PRODUCT_RESET_NORMAL},
    {BOOT_REBOOT,"recovery",PIANO_PRODUCT_RESET_RECOVERY},
    {BOOT_REBOOT,"bootloader",PIANO_PRODUCT_RESET_BOOTLOADER},
    {BOOT_REBOOT,"edl",PIANO_PRODUCT_RESET_EDL},
  };
  for(UINTN i=0;i<ARRAY_SIZE(cases);++i){
    struct bootmenu_item item={.cfg={.mode=cases[i].mode}};
    strcpy(item.cfg.key,cases[i].arg);
    struct bootmenu bm={.selected=&item};
    reset(TRUE);
    bootmenu_boot(&bm);
    assert(pending&&reset_target==cases[i].target&&reboot_requests==1&&gui_exits==1);
    assert(!legacy_boots&&!native_resets&&!config_saves&&!message_errors);
    reset(TRUE);request_failure=TRUE;
    bootmenu_boot(&bm);
    assert(!pending&&!gui_exits&&message_errors==1&&reboot_requests==1);
    assert(!legacy_boots&&!native_resets&&!config_saves);
    reset(FALSE);
    bootmenu_boot(&bm);
    assert(legacy_boots==1&&!reboot_requests&&!gui_exits);
    allow_native_reset=TRUE;
    assert(run_boot_reboot(&item.cfg)<0&&native_resets==1&&config_saves==1);
  }
}
static VOID test_autoboot(VOID){
  reset(TRUE);
  struct bootmenu_item item={.cfg={.mode=BOOT_EXIT,.ident="linux"}};
  lv_obj_t label={.hidden=true};
  struct bootmenu bm={.selected=&item,.time=&label,.anim=true,.timeout=5};
  bootmenu_auto_boot(&bm);
  assert(bm.auto_boot==&countdown_timer&&countdown_timer.callback);
  countdown_idle=true;countdown_tick=100;
  countdown_timer.callback(&countdown_timer);
  assert(label.hidden&&!bm.auto_boot_started);
  bm.anim_done=true;
  countdown_timer.callback(&countdown_timer);
  assert(!label.hidden&&label.seconds==5&&!navigation_requests);
  countdown_tick=2100;
  countdown_timer.callback(&countdown_timer);
  assert(!label.hidden&&label.seconds==3&&!navigation_requests);
  countdown_idle=false;
  countdown_timer.callback(&countdown_timer);
  assert(label.hidden&&!navigation_requests&&bm.auto_boot);
  countdown_idle=true;countdown_tick=5099;
  countdown_timer.callback(&countdown_timer);
  assert(!label.hidden&&label.seconds==1&&!navigation_requests);
  countdown_tick=5100;
  countdown_timer.callback(&countdown_timer);
  assert(label.hidden&&!bm.auto_boot&&navigation_requests==1&&
    navigation_action==PIANO_PRODUCT_ACTION_REQUEST_BOOT_STABLE&&gui_exits==1);
  reset(TRUE);
  bm=(struct bootmenu){.selected=&item,.time=&label,.timeout=5};
  bootmenu_auto_boot(&bm);
  bootmenu_remove_auto_boot_cb(&(lv_event_t){.user_data=&bm});
  assert(label.hidden&&!countdown_timer.callback&&!navigation_requests);
}
int main(VOID){
  bs=(EFI_BOOT_SERVICES){.WaitForEvent=Wait,.CreateEvent=Create,.SetTimer=SetTimer,.CloseEvent=Close,.CheckEvent=Check,.LocateProtocol=Locate};gBS=&bs;
  rt=(EFI_RUNTIME_SERVICES){.ResetSystem=ResetSystem};gRT=&rt;
  input=(EFI_SIMPLE_TEXT_INPUT_PROTOCOL){.ReadKeyStroke=KeyRead,.WaitForKey=(VOID *)3};
  output=(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL){.QueryMode=Query,.SetCursorPosition=Cursor,.SetAttribute=Attribute,.Mode=&output_mode};
  st=(EFI_SYSTEM_TABLE){.ConIn=&input,.ConOut=&output,.BootServices=&bs};gST=&st;
  for(action=1;action<=3;++action){
    reset(TRUE);assert(UiWaitForEvent((VOID *)3)==UIEventReturnCore&&event_close==1&&reads==0&&waits==1);
    reset(TRUE);EFI_INPUT_KEY key={.UnicodeChar=123,.ScanCode=99};assert(WaitForKeyStroke(&key)==EFI_ABORTED&&key.UnicodeChar==123&&key.ScanCode==99&&waits==1&&reads==1);
    reset(TRUE);UiEntry(TRUE);assert(pending&&front_init==1&&front_free==1&&!reset_reminders&&callbacks==1&&discards==1&&package_unreg==1&&allocated==freed&&user.Action==BROWSER_ACTION_NONE&&!gMisMatch);
    reset(TRUE);ShellInfoObject.NewShellParametersProtocol=AllocateZeroPool(sizeof(*ShellInfoObject.NewShellParametersProtocol));
    assert(DoShellPrompt()==EFI_ABORTED&&pending&&commands==0&&buffer_restores==1&&allocated==freed+1);
    ShellInfoObject.NewEfiShellProtocol=AllocateZeroPool(sizeof(template));*ShellInfoObject.NewEfiShellProtocol=template;
    ShellInfoObject.UserBreakTimer=(VOID *)8;ShellInfoObject.ImageDevPath=AllocateZeroPool(8);ShellInfoObject.FileDevPath=AllocateZeroPool(8);
    ShellInfoObject.ShellInitSettings.FileName=AllocateZeroPool(8);ShellInfoObject.ShellInitSettings.FileOptions=AllocateZeroPool(8);
    ShellInfoObject.HiiHandle=AllocateZeroPool(8);ShellInfoObject.ConsoleInfo=AllocateZeroPool(sizeof(*ShellInfoObject.ConsoleInfo));
    assert(ActualShellCleanup()==EFI_SUCCESS&&env_cleanup==1&&param_cleanup==1&&logger_cleanup==1&&cwd_cleanup==1&&envlist_cleanup==1&&allocated==freed);
  }
  reset(FALSE);assert(UiWaitForEvent((VOID *)3)==UIEventKey&&event_close==1&&!pending);
  // Legacy Null binding consumes only the genuine keyboard key.
  reset(FALSE);EFI_INPUT_KEY key={0};assert(WaitForKeyStroke(&key)==EFI_SUCCESS&&key.UnicodeChar==CHAR_CARRIAGE_RETURN&&!pending);
  reset(TRUE);pending=TRUE;assert(ActualMenu()==EFI_SUCCESS&&reads==0&&waits==0&&allocated==freed);
  reset(TRUE);pending=TRUE;USER_INPUT edit={.InputValue={AllocateZeroPool(12),12}};assert(ActualInputBranch(edit)==EFI_SUCCESS&&allocated==freed&&!processed_input&&!checked_config);
  reset(TRUE);pending=TRUE;display_buffer=AllocateZeroPool(12);MOCK_STATEMENT statement={.CurrentValue={display_buffer}};edit=(USER_INPUT){.SelectedStatement=&statement,.InputValue={display_buffer,12}};
  assert(ActualInputBranch(edit)==EFI_SUCCESS&&allocated==freed&&!processed_input&&!checked_config);
  reset(TRUE);SetupResetReminder();assert(pending&&reset_reminders==1&&waits==1&&allocated==freed);
  reset(TRUE);remote_on_wait=FALSE;SetupResetReminder();assert(pending&&reboot_requests==1&&!native_resets&&allocated==freed);
  reset(TRUE);remote_on_wait=FALSE;request_failure=TRUE;SetupResetReminder();assert(!pending&&reboot_requests==1&&!native_resets&&allocated==freed);
  reset(FALSE);allow_native_reset=TRUE;SetupResetReminder();assert(native_resets==1&&!reboot_requests&&allocated==freed);
  test_setup_reboot();
  reset(TRUE);assert(adv_reboot(REBOOT_COLD,NULL)==0&&pending&&reboot_requests==1&&!native_resets);
  reset(TRUE);assert(adv_reboot(REBOOT_RESTART,NULL)==0&&pending&&reboot_requests==1&&!native_resets);
  reset(TRUE);request_failure=TRUE;assert(adv_reboot(REBOOT_COLD,NULL)==-1&&errno==EIO&&!pending&&!native_resets);
  for(UINTN cmd=0;cmd<REBOOT_DATA;++cmd){reset(TRUE);assert(adv_reboot((enum reboot_cmd)cmd,NULL)==0&&pending&&reboot_requests==1&&!native_resets);
    assert(reset_target==(cmd==REBOOT_HALT||cmd==REBOOT_POWEROFF?PIANO_PRODUCT_RESET_SHUTDOWN:cmd==REBOOT_RECOVERY?PIANO_PRODUCT_RESET_RECOVERY:cmd==REBOOT_FASTBOOT?PIANO_PRODUCT_RESET_BOOTLOADER:cmd==REBOOT_EDL?PIANO_PRODUCT_RESET_EDL:PIANO_PRODUCT_RESET_NORMAL));}
  reset(TRUE);assert(adv_reboot(REBOOT_DATA,"recovery")==0&&reset_target==PIANO_PRODUCT_RESET_RECOVERY);
  reset(TRUE);assert(adv_reboot(REBOOT_DATA,NULL)==-1&&errno==EOPNOTSUPP&&!reboot_requests&&!native_resets);
  reset(FALSE);allow_native_reset=TRUE;assert(adv_reboot(REBOOT_COLD,NULL)==-1&&native_resets==1&&!reboot_requests);
  test_power_menu();
  reset(TRUE);boot_init_configs();assert(!entry_count); // Entries now come from the built-in static config.
  struct bootmenu_item item={.cfg={.mode=BOOT_EXIT,.ident="linux"}};struct bootmenu bm={.selected=&item};bootmenu_boot(&bm);assert(navigation_action==7&&navigation_requests==1&&gui_exits==1&&!legacy_boots&&!native_resets);
  strcpy(item.cfg.ident,"setup");bootmenu_boot(&bm);assert(navigation_action==2&&navigation_requests==2&&gui_exits==2&&!legacy_boots&&!native_resets);
  strcpy(item.cfg.ident,"shell");bootmenu_boot(&bm);assert(navigation_action==3&&navigation_requests==3&&gui_exits==3&&!legacy_boots&&!native_resets);
  strcpy(item.cfg.ident,"continue");bootmenu_boot(&bm);assert(continue_requests==1&&gui_exits==4&&!legacy_boots&&!native_resets);
  reset(TRUE);request_failure=TRUE;strcpy(item.cfg.ident,"continue");bootmenu_boot(&bm);assert(continue_requests==1&&message_errors==1&&!gui_exits&&!legacy_boots&&!native_resets);
  reset(TRUE);request_failure=TRUE;strcpy(item.cfg.ident,"setup");bootmenu_boot(&bm);assert(navigation_requests==1&&!gui_exits&&!legacy_boots&&!native_resets);
  reset(TRUE);item.cfg.mode=BOOT_EFI;bootmenu_boot(&bm);assert(efi_boots==1&&gui_exits==1&&!legacy_boots&&!message_errors);
  reset(TRUE);request_failure=TRUE;item.cfg.mode=BOOT_EFI;bootmenu_boot(&bm);assert(efi_boots==1&&!gui_exits&&message_errors==1);
  reset(FALSE);boot_init_configs();assert(!entry_count);bootmenu_boot(&bm);assert(legacy_boots==1&&!navigation_requests&&!gui_exits);
  EFI_BOOT_MANAGER_LOAD_OPTION options[]={{3,TRUE},{19,FALSE},{42,FALSE},{0x10000,FALSE}};
  reset(TRUE);BootFromSelectOption(options,ARRAY_SIZE(options),1);
  assert(picker_selections==1&&selected_boot_number==42&&pending&&!legacy_boots);
  reset(TRUE);BootFromSelectOption(options,ARRAY_SIZE(options),2);
  assert(!picker_selections&&!pending&&!legacy_boots);
  BootFromSelectOption(options,ARRAY_SIZE(options),3);
  BootFromSelectOption(options,ARRAY_SIZE(options),4);
  assert(!picker_selections&&!pending&&!legacy_boots&&!native_resets);
  reset(FALSE);BootFromSelectOption(options,ARRAY_SIZE(options),0);
  assert(!picker_selections&&!pending&&legacy_boots==1&&selected_boot_number==19);
  reset(TRUE);assert(ShellCommandRunReset(NULL,gST)==SHELL_SUCCESS&&pending&&reboot_requests==1&&!native_resets&&reset_packages==1&&allocated==freed);
  for(UINTN option=1;option<=4;++option){reset(TRUE);reset_option=option;assert(ShellCommandRunReset(NULL,gST)==SHELL_UNSUPPORTED&&!pending&&!reboot_requests&&!native_resets&&reset_packages==1&&allocated==freed);}
  reset(TRUE);request_failure=TRUE;assert(ShellCommandRunReset(NULL,gST)==SHELL_DEVICE_ERROR&&!pending&&!native_resets&&reset_packages==1&&allocated==freed);
  reset(FALSE);allow_native_reset=TRUE;assert(ShellCommandRunReset(NULL,gST)==SHELL_SUCCESS&&native_resets==1&&!reboot_requests&&reset_packages==1&&allocated==freed);
  test_autoboot();
  puts("Actual patched Setup/Shell wait, UI cleanup, shared-core return and USB-aware startup countdown passed");return 0;
}
