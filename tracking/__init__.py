# SPDX-License-Identifier: AGPL-3.0-only
"""Crash-tolerant field mapping with lines and related asset points.

This package facade re-exports the names other modules use; the modules of
tracking/ hold the code.
"""
# Explicit aliases retain the public facade and test patch seams.
import os as os
import time as time
import ujson as ujson
import geo as geo
from pointstore import FlashPointStore as FlashPointStore
try:
    import hashlib
except ImportError:  # pragma: no cover
    import uhashlib as hashlib  # noqa: F401 - fallback facade re-export for test patches
from cfg import CONFIG as CONFIG, log as log
from tracking.common import (ARCHIVE_VERTEX_BYTES as ARCHIVE_VERTEX_BYTES,
                             CHECKPOINT_BATCH_EVENTS as CHECKPOINT_BATCH_EVENTS,
                             CHECKPOINT_IO_SERVICE_MS as CHECKPOINT_IO_SERVICE_MS,
                             FLASH_RECHECK_WRITES as FLASH_RECHECK_WRITES,
                             LEGACY_SCHEMA_VERSIONS as LEGACY_SCHEMA_VERSIONS,
                             MAX_FEATURES as MAX_FEATURES,
                             MAX_LINES_PER_PROJECT as MAX_LINES_PER_PROJECT,
                             MAX_LINE_GAP_M as MAX_LINE_GAP_M, MAX_PROJECTS as MAX_PROJECTS,
                             MAX_VERTICAL_STEP_M as MAX_VERTICAL_STEP_M,
                             MEASUREMENT_GATE_KEYS as MEASUREMENT_GATE_KEYS,
                             MIN_FLASH_RESERVE_PERCENT as MIN_FLASH_RESERVE_PERCENT,
                             OBJECT_TYPES as OBJECT_TYPES,
                             OPERATIONAL_FLASH_HEADROOM_BYTES as OPERATIONAL_FLASH_HEADROOM_BYTES,
                             SCHEMA_VERSION as SCHEMA_VERSION,
                             SEGMENT_HARD_LIMIT_BYTES as SEGMENT_HARD_LIMIT_BYTES,
                             SEGMENT_MAX_BYTES as SEGMENT_MAX_BYTES,
                             TARGET_MAX_FEATURES as TARGET_MAX_FEATURES,
                             _EPOCH_OFFSET as _EPOCH_OFFSET, _add_time_fields as _add_time_fields,
                             _expanded_archive_record as _expanded_archive_record,
                             _now_seconds as _now_seconds, _profile_id as _profile_id,
                             _profile_id_valid as _profile_id_valid,
                             _sample_counts as _sample_counts, _utc_fields as _utc_fields)
from tracking.guards import (ArchiveIndexUnavailable as ArchiveIndexUnavailable,
                             ArchiveNotFound as ArchiveNotFound,
                             MeasurementRejected as MeasurementRejected,
                             REQUEST_TAG_LIMIT as REQUEST_TAG_LIMIT, StorageBusy as StorageBusy,
                             StorageReserveError as StorageReserveError,
                             UNDO_UNCHECKED as UNDO_UNCHECKED,
                             UndoCandidateChanged as UndoCandidateChanged,
                             _ReaderGuard as _ReaderGuard)
from tracking.frames import (CRS_NOTE as CRS_NOTE, FrameAssignmentError as FrameAssignmentError,
                             HEIGHT_KEYS as HEIGHT_KEYS,
                             RESERVED_FRAME_NAMES as RESERVED_FRAME_NAMES,
                             SUMMARY_REFRESH_PASSES as SUMMARY_REFRESH_PASSES,
                             SUMMARY_SCAN_BATCH as SUMMARY_SCAN_BATCH,
                             _FRAME_ASSIGNMENT_MESSAGES as _FRAME_ASSIGNMENT_MESSAGES,
                             _clean_assigned_frame as _clean_assigned_frame,
                             _count_frame as _count_frame, _effective_frame as _effective_frame,
                             _frame_assignment as _frame_assignment,
                             _frame_fields as _frame_fields, _height_fields as _height_fields,
                             _line_frame as _line_frame)
from tracking.validation import (_COORDINATE_BOUNDS as _COORDINATE_BOUNDS,
                                 _exact_component_ok as _exact_component_ok,
                                 _legacy_coordinate as _legacy_coordinate,
                                 _upgrade_event as _upgrade_event,
                                 _validate_coordinate as _validate_coordinate,
                                 _validate_legacy_coordinate as _validate_legacy_coordinate,
                                 _validate_measurement as _validate_measurement,
                                 upgrade_restore_backup as upgrade_restore_backup,
                                 validate_backup as validate_backup)
from tracking.fixes import (FIELD_SETUP_KEYS as FIELD_SETUP_KEYS,
                            _configured_antenna_height_mm as _configured_antenna_height_mm,
                            _distance_m as _distance_m, _gate_current as _gate_current,
                            _ntrip_mount as _ntrip_mount, _reference_frame as _reference_frame,
                            _reference_frame_epoch as _reference_frame_epoch,
                            _setup_stamps as _setup_stamps, average_fixes as average_fixes,
                            field_setup as field_setup, measurement_gate as measurement_gate,
                            measurement_gate_deviations as measurement_gate_deviations,
                            project_to_line as project_to_line, quality_check as quality_check,
                            receiver_sigma_stats as receiver_sigma_stats,
                            validate_field_setup as validate_field_setup,
                            validate_measurement_gate as validate_measurement_gate)
from tracking.model import (ACTIVITY_EVENTS as ACTIVITY_EVENTS, EVENT_HANDLERS as EVENT_HANDLERS,
                            MAP_CHANGE_BUILDERS as MAP_CHANGE_BUILDERS,
                            _event_activity as _event_activity)
from tracking.core import Tracker


tracker = Tracker(autoload=False, point_store_autoload=False)
