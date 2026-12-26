# SPDX-License-Identifier: MIT
# A mirrored pair of small PDK decoupling cells breaks up the long
# run of abutting filler diffusion along the ground rail at 11.34 um.
# Both sites are clear of signal metal. The normal fill step covers all
# remaining sites, and the complete layout goes through DRC and LVS.
source inputs.tcl
set ::env(_TCL_ENV_IN) [file normalize inputs.tcl]
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
define_corners {*}$::env(STA_CORNERS)
foreach c $::env(STA_CORNERS) {
    set spec [string range $c 4 end]
    read_liberty -corner $c /pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_${spec}.lib
}
read_db $::env(CURRENT_ODB)
set_global_vars
read_sdc $::env(ECO_SDC)
set_propagated_clock [all_clocks]
set block [ord::get_db_block]
set cell [[ord::get_db] findMaster sg13cmos5l_decap_4]
if {[$cell getWidth] != 1920 || [$cell getHeight] != 3780} {error "Unexpected decap dimensions"}
foreach {row orient y} {1 MX 7560 2 R0 11340} {
    set spacer [odb::dbInst_create $block $cell TAP_DECAP_$row]
    $spacer setOrient $orient
    $spacer setLocation 1450080 $y
    $spacer setPlacementStatus PLACED
    $spacer setSourceType DIST
}
check_placement -verbose
write_views
