# The kernel and userspace builders have already prepared the final binaries.
%global __os_install_post %{nil}
%global debug_package %{nil}
%global _build_id_links none
%global _binary_payload w3.zstdio
%global _buildhost sunuefi
%global clamp_mtime_to_source_date_epoch 1
%global use_source_date_epoch_as_buildtime 1
AutoReq: no
AutoProv: %{?sunuefi_auto_prov:yes}%{!?sunuefi_auto_prov:no}
Name: %{sunuefi_name}
%{?sunuefi_epoch:Epoch: %{sunuefi_epoch}}
Version: %{sunuefi_version}
Release: %{sunuefi_release}
Summary: %{sunuefi_summary}
License: %{sunuefi_license}
URL: %{sunuefi_url}
%{?sunuefi_requires:Requires: %{sunuefi_requires}}
%{?sunuefi_provides:Provides: %{sunuefi_provides}}
%{?sunuefi_conflicts:Conflicts: %{sunuefi_conflicts}}
%{?sunuefi_obsoletes:Obsoletes: %{sunuefi_obsoletes}}

%description
%{sunuefi_description}

%install
mkdir -p %{buildroot}
if [ -n "$SUNUEFI_RPM_TREE" ]; then
    cp -a "$SUNUEFI_RPM_TREE/." %{buildroot}/
fi

%if %{defined sunuefi_pre}
%pre -f %{_sourcedir}/pre
%endif
%if %{defined sunuefi_post}
%post -f %{_sourcedir}/post
%endif
%if %{defined sunuefi_preun}
%preun -f %{_sourcedir}/preun
%endif
%if %{defined sunuefi_postun}
%postun -f %{_sourcedir}/postun
%endif

%files %{?sunuefi_files:-f %{_sourcedir}/files}
%defattr(-,root,root,-)
