"""Pin local kernel paths used for plane, printk and IN_FORMATS review, offline."""
import hashlib
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]
MARKERS = {
    'drivers/gpu/drm/drm_atomic.c': ['drm_atomic_plane_check(', 'is_power_of_2(val & DRM_MODE_ROTATE_MASK)',
        'DRM_DEBUG_ATOMIC("[PLANE:%d:%s] invalid pixel format', 'DRM_DEBUG_ATOMIC("[PLANE:%d:%s] switching CRTC directly'],
    'drivers/gpu/drm/drm_atomic_helper.c': ['drm_atomic_helper_check_planes('],
    'drivers/gpu/drm/drm_drv.c': ['unsigned int drm_debug = 0;'],
    'drivers/gpu/drm/drm_plane.c': ['int drm_plane_check_pixel_format(', 'if (!plane->funcs->format_mod_supported)',
        'if (config->allow_fb_modifiers)', 'create_in_format_blob(dev, plane);',
        'drm_object_attach_property(&plane->base, config->modifiers_property', 'if (!plane->modifier_count)'],
    'drivers/gpu/drm/drm_print.c': ['void drm_err(', 'printk(KERN_ERR "[" DRM_NAME ":%ps] *ERROR* ',
        'void drm_dbg(', 'if (!(drm_debug & category))'],
    'drivers/gpu/drm/drm_property.c': ['int drm_mode_getblob_ioctl('],
    'kernel/printk/printk.c': ['static ssize_t devkmsg_read(', 'static loff_t devkmsg_llseek(', 'case SEEK_END:',
        'static int devkmsg_open(', 'msg_print_ext_header(', 'msg_print_ext_body(', 'append_char(&p, e, \'\\n\')'],
    'drivers/char/mem.c': ['[11] = { "kmsg"'],
    'techpack/display/msm/msm_fb.c': ['struct drm_framebuffer *msm_framebuffer_init(', 'int msm_fb_obj_get_attrs(',
        'NULL attachment in gem object flags'],
    'techpack/display/msm/sde/sde_plane.c': ['#define pr_fmt(fmt)',
        '#define SDE_ERROR_PLANE', 'sde_plane_duplicate_state(', 'sde_plane_reset(',
        'static int sde_plane_rot_atomic_check(', 'static int _sde_atomic_check_decimation_scaler(',
        'static int _sde_plane_validate_scaler_v2(', 'static int _sde_plane_validate_shared_crtc(',
        'static int _sde_plane_validate_fb(', 'static int sde_plane_sspp_atomic_check(',
        'static int sde_plane_atomic_check(', 'drm_universal_plane_init(dev, plane, 0xff,']
        + ['static int _sde_plane_validate_shared_crtc('],
    'techpack/display/msm/sde/sde_kms.c': ['static int _sde_kms_hw_init_blocks(',
        '_sde_kms_drm_obj_init(sde_kms);', 'rc = _sde_kms_hw_init_blocks(sde_kms, dev, priv);',
        'dev->mode_config.allow_fb_modifiers = true;', 'plane = sde_plane_init(dev, catalog->sspp[i].id, primary,'],
    'techpack/display/msm/sde/sde_kms.h': ['#define SDE_ERROR(fmt, ...)', '#define SDE_DEBUG(fmt, ...)'],
    'techpack/display/msm/sde/sde_encoder.c': ['#define SDE_ERROR_ENC'],
    'techpack/display/msm/sde/sde_crtc.c': ['static int _sde_crtc_atomic_check_pstates(',
        'static int _sde_crtc_check_zpos(', 'static int _sde_crtc_check_secure_state(',
        'int sde_crtc_state_find_plane_fb_modes(', 'static int _sde_crtc_validate_src_split_order(',
        'static int _sde_crtc_check_dest_scaler_data(', 'static int _sde_crtc_check_rois(',
        'static int sde_crtc_atomic_check('],
}


def lines_of(found, path, text):
    record = next(m for m in found[path]['markers'] if m['text'] == text)
    return record['lines']


def main():
    upstream = ROOT / 'local/upstream'
    lock = json.loads((upstream / 'kernel-source-lock.json').read_text())
    archive = upstream / lock['archive']
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == lock['sha256']
    found = {}
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar:
            relative = member.name.partition('/')[2]
            if relative in MARKERS:
                data = tar.extractfile(member).read()
                target = upstream / 'graphics-kernel-review' / relative
                if target.exists():
                    assert target.read_bytes() == data, relative
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                lines = data.decode().splitlines()
                markers = []
                for text in MARKERS[relative]:
                    matching = [i + 1 for i, line in enumerate(lines) if text in line]
                    if not matching:
                        raise ValueError(f'Missing marker {relative}: {text}')
                    markers.append(dict(text=text, lines=matching))
                found[relative] = dict(sha256=hashlib.sha256(data).hexdigest(), markers=markers)
    assert set(found) == set(MARKERS)
    read = lambda path: (upstream / 'graphics-kernel-review' / path).read_text()
    plane = read('techpack/display/msm/sde/sde_plane.c')
    kms_h = read('techpack/display/msm/sde/sde_kms.h')
    enc = read('techpack/display/msm/sde/sde_encoder.c')
    drm_print = read('drivers/gpu/drm/drm_print.c')
    drm_drv = read('drivers/gpu/drm/drm_drv.c')
    drm_plane = read('drivers/gpu/drm/drm_plane.c')
    sde_kms = read('techpack/display/msm/sde/sde_kms.c')
    log_filter = dict(
        sde_error_expands_to_pr_err='#define SDE_ERROR(fmt, ...) pr_err("[sde error]" fmt' in kms_h,
        sde_plane_pr_fmt_adds_drm_prefix='#define pr_fmt(fmt)\t"[drm:%s:%d] " fmt' in plane,
        sde_error_plane_expands_to_plane_prefix='SDE_ERROR("plane%d "' in plane,
        sde_encoder_error_expands_to_enc_prefix='SDE_ERROR("enc%d "' in enc,
        drm_error_prints_kern_err_star_error='printk(KERN_ERR "[" DRM_NAME ":%ps] *ERROR* ' in drm_print,
        drm_err_is_kern_err='printk(KERN_ERR "[" DRM_NAME ":%ps] *ERROR* ' in drm_print,
        drm_debug_default_zero='unsigned int drm_debug = 0;' in drm_drv,
        drm_dbg_gated_by_drm_debug='if (!(drm_debug & category))' in drm_print,
        sde_debug_falls_back_to_pr_debug='pr_debug(fmt, ##__VA_ARGS__);' in kms_h,
        filter_error_markers=['[sde error]', '*ERROR*'],
        filter_warning_or_higher_drm_prefix_level_max=4,
        silent_by_default=['DRM_DEBUG_ATOMIC/DRM_DEBUG_KMS (drm_dbg, drm_debug=0)',
                           'SDE_DEBUG (pr_debug/drm_dbg, dynamic debug off)'],
    )
    assert all(log_filter[key] for key in ('sde_error_expands_to_pr_err', 'sde_plane_pr_fmt_adds_drm_prefix',
        'drm_error_prints_kern_err_star_error', 'drm_debug_default_zero', 'drm_dbg_gated_by_drm_debug'))
    drm_obj_call = lines_of(found, 'techpack/display/msm/sde/sde_kms.c', '_sde_kms_drm_obj_init(sde_kms);')[0]
    hw_blocks_call = lines_of(found, 'techpack/display/msm/sde/sde_kms.c', 'rc = _sde_kms_hw_init_blocks(sde_kms, dev, priv);')[0]
    allow_modifiers = lines_of(found, 'techpack/display/msm/sde/sde_kms.c', 'dev->mode_config.allow_fb_modifiers = true;')[0]
    assert hw_blocks_call < allow_modifiers and drm_obj_call < hw_blocks_call
    in_formats = dict(
        sde_kms_plane_init_lines=lines_of(found, 'techpack/display/msm/sde/sde_kms.c', 'plane = sde_plane_init(dev, catalog->sspp[i].id, primary,')[:1],
        drm_obj_init_call_line=drm_obj_call,
        hw_init_blocks_call_line=hw_blocks_call,
        allow_fb_modifiers_true_line=allow_modifiers,
        planes_created_before_allow_fb_modifiers=True,
        sde_plane_init_passes_null_modifiers='NULL, type, NULL);' in plane,
        sde_plane_funcs_has_no_format_mod_supported='format_mod_supported' not in plane,
        drm_plane_create_in_format_blob_gated='if (config->allow_fb_modifiers)' in drm_plane and
            'create_in_format_blob(dev, plane);' in drm_plane,
        drm_plane_attaches_modifiers_property='drm_object_attach_property(&plane->base, config->modifiers_property' in drm_plane,
        drm_plane_modifier_zero_bypass='if (!plane->modifier_count)' in drm_plane,
        expected_linear_status_only_if_installed='IN_FORMATS property absent when allow_fb_modifiers was false at plane init (-1)',
    )
    assert in_formats['sde_plane_init_passes_null_modifiers'] and in_formats['sde_plane_funcs_has_no_format_mod_supported']
    assert in_formats['drm_plane_create_in_format_blob_gated'] and in_formats['drm_plane_attaches_modifiers_property']
    rejection_analysis = dict(
        drm_core_plane_check_debug_only=True,
        drm_core_checks_expected_satisfied=[
            'CRTC and FB both set', 'possible_crtcs includes selected CRTC', 'format is in plane format_types',
            'modifier_count is zero so drm_plane_check_pixel_format returns 0 after format match',
            'CRTC/source bounds within 1080x2400 framebuffer', 'old CRTC was null so direct CRTC switch check does not trigger'],
        sde_fb_attr_internal_einval_ignored='_sde_plane_validate_fb only rejects when msm_fb_obj_get_attrs returns 0 and flags conflict; no import_attach returns -EINVAL and skips that branch',
        sde_shared_crtc_logged_candidate='_sde_plane_validate_shared_crtc logs SDE_ERROR_PLANE if a continuous-splash pipe belongs to another CRTC',
        scaler_v2_not_entered='sde_plane_duplicate_state/reset leave scaler_check_state zero (SDE_PLANE_SCLCHECK_NONE) unless userspace sets scaler properties',
        crtc_plane_mask_transition_needs_old_plane_mask='_sde_crtc_check_secure_state_smmu_translation requires state->plane_mask and old crtc->state->plane_mask; old inactive baseline has zero',
    )
    report = dict(kernel_commit=lock['commit'], archive_sha256=lock['sha256'], files=found,
                  source_matches_pinned_archive=True, kernel_modified=False,
                  log_filter_audit=log_filter, in_formats_audit=in_formats,
                  rejection_analysis=rejection_analysis,
                  forward_einval_root_cause_confirmed=False)
    (ROOT / 'docs/kms-plane-source-audit.json').write_text(json.dumps(report, indent=2) + '\n')
    print('Pinned archive verified; reviewed kernel files:', len(found))


if __name__ == '__main__':
    main()