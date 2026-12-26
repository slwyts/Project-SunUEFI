"""Compile actual Mu capability conversion and CoreGetMemoryMap emission lines."""
import re
def actual_function(text,name):
 match=re.search(r'(?:static\s+)?(?:UINT64|VOID)\s+\n?'+re.escape(name)+r'\s*\([^)]*\)\s*\{',text)
 if not match:raise AssertionError('missing actual Mu function '+name)
 pos=match.end();depth=1
 while depth:
  depth+=(text[pos]=='{')-(text[pos]=='}');pos+=1
 return text[match.start():pos]
def write_mu_map_fixture(root, directory):
 base=root/'upstream/Mu-Silicium/Mu_Basecore/MdeModulePkg/Core/Dxe'
 gcd=(base/'Gcd/Gcd.c').read_text();page=(base/'Mem/Page.c').read_text();main=(base/'DxeMain.h').read_text()
 table=re.search(r'GCD_ATTRIBUTE_CONVERSION_ENTRY\s+mAttributeConversionTable\[\]\s*=\s*\{.*?\n\};',gcd,re.S)
 output=re.search(r'MemoryMapEnd->PhysicalStart\s*= Entry->Start;\s*MemoryMapEnd->VirtualStart\s*= 0;\s*MemoryMapEnd->NumberOfPages\s*= EFI_SIZE_TO_PAGES \(\(UINTN\)\(Entry->End - Entry->Start \+ 1\)\);\s*MemoryMapEnd->Attribute\s*= Entry->Attribute;\s*SetEfiMemoryDescriptorType \(MemoryMapEnd, Entry->Type\);',page)
 clear=re.search(r'MemoryMap->Attribute &= ~\(UINT64\)EFI_MEMORY_ACCESS_MASK;',page)
 if not table or not output or not clear:raise AssertionError('actual Mu capability/map emission drift')
 definitions='\n'.join(re.findall(r'(?m)^#define EFI_MEMORY_(?:PRESENT|INITIALIZED|TESTED)\s+[^\n]+',main))
 (directory / 'ActualMuMemoryMap.inc').write_text('\n'.join((
     definitions, table.group(),
     actual_function(gcd, 'CoreConvertResourceDescriptorHobAttributesToCapabilities'),
     actual_function(page, 'SetEfiMemoryDescriptorType'),
 )))
 (directory / 'ActualMuDescriptor.inc').write_text(output.group())
 (directory / 'ActualMuClearPermissions.inc').write_text(clear.group())
