# SPDX-License-Identifier: MIT
# harden.py verifies the entire routed DEF before using these coordinates.
set d [file normalize [lindex [glob ../routing/*-openroad-detailedrouting] 0]]
set ::env(SCRIPTS_DIR) [lindex [glob /nix/store/*-env/lib/python*/site-packages/librelane/scripts] 0]
set ::env(STEP_DIR) [pwd]
set ::env(_TCL_ENV_IN) [file join [pwd] inputs.tcl]
source $::env(_TCL_ENV_IN)
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
define_corners {*}$::env(STA_CORNERS)
foreach c $::env(STA_CORNERS) {
    set spec [string range $c 4 end]
    read_liberty -corner $c /pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_${spec}.lib
}
read_db $::env(CURRENT_ODB)
set_global_vars
read_sdc $d/resolved.sdc
source $::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_routing_layers.tcl

# Keep the diode west of the reset wire on Metal1. Use the free track
# at 252.42 um to reach the long Metal2 segment with one via.
set block [ord::get_db_block]
set db [ord::get_db]
set tech [$block getTech]
set net [$block findNet net1871]
set inst [odb::dbInst_create $block [$db findMaster sg13cmos5l_antennanp] ANTENNA_386]
$inst setOrient MX
$inst setLocation 1182720 249480
$inst setPlacementStatus PLACED
[$inst findITerm A] connect $net
source $::env(SCRIPTS_DIR)/openroad/common/set_power_nets.tcl
set_global_connections
set enc [odb::dbWireEncoder]
$enc append [$net getWire]
$enc newPath [$tech findLayer Metal1] ROUTED
$enc addPoint 1183200 252420
$enc addPoint 1187040 252420
$enc addTechVia [$tech findVia Via1_XY]
$enc end
check_placement -verbose
if {[check_antennas -report_file antenna.rpt -verbose]} {error "Antenna violation after repair"}
write_views
