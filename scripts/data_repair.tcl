# SPDX-License-Identifier: MIT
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
source $::env(SCRIPTS_DIR)/openroad/common/set_rc.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_routing_layers.tcl
source $::env(SCRIPTS_DIR)/openroad/common/set_layer_adjustments.tcl
set block [ord::get_db_block]
set scale [$block getDbUnitsPerMicron]
# Leave the routed cells exactly where they are during legalization.
set locked {}
foreach inst [$block getInsts] {
    if {[$inst getPlacementStatus] eq "PLACED"} {
        lappend locked $inst
        $inst setPlacementStatus FIRM
    }
}
if {$::env(OPERATION) eq "protection"} {
    if {[check_antennas -report_file before.rpt]} {
        repair_antennas sg13cmos5l_antennanp -ratio_margin 12 -allow_congestion
    }
    foreach inst $locked {$inst setPlacementStatus PLACED}
    check_placement -verbose
    report_check_types -max_fanout -violators > fanout.rpt
    write_views
    exit
} elseif {$::env(OPERATION) eq "antenna"} {
    puts "Antenna preparation"
    check_antennas -report_file before.rpt
    repair_antennas sg13cmos5l_antennanp -ratio_margin 12 -allow_congestion
    global_route -start_incremental
    set i 0
    foreach instance $::env(TARGETS) {
        set cell [$block findInst $instance]
        if {![string match sg13cmos5l_df* [[$cell getMaster] getName]]} {error "Unexpected endpoint $instance"}
        set term [$cell findITerm D]
        set net [$term getNet]
        if {[$net getSigType] ne "SIGNAL"} {error "Unexpected signal type at $instance/D"}
        lassign [$cell getLocation] x y
        set loc [list [expr {1.0*$x/$scale}] [expr {1.0*$y/$scale}]]
        incr i
        puts "Repairing hold to $instance/D on [$net getName]"
        insert_buffer -buffer_cell sg13cmos5l_dlygate4sd3_1 -load_pins [list $instance/D] -location $loc -buffer_name hold_fix_$i -net_name hold_data_$i
    }
} elseif {$::env(OPERATION) eq "data"} {
    # Only the measured data violations approved for this implementation.
    # Disable resizer edits on every other net, including all clock and gate pins.
    set targets {}
    set block [ord::get_db_block]
    foreach item $::env(TARGETS) {
        lassign $item driver name count
        set net [$block findNet $name]
        if {$net eq "NULL" || [$net getSigType] ne "SIGNAL"} {error "Unexpected signal $name"}
        if {[$net getITermCount]+[$net getBTermCount] != $count+1 || $count<=8} {
            error "Fanout changed on $name"
        }
        set source ""
        foreach pin [$net getITerms] {
            set port [[$pin getMTerm] getName]
            if {$port in {CLK GCLK GATE RESET_B}} {error "Excluded timing pin on $name"}
            if {[$pin getIoType] eq "OUTPUT"} {set source [[$pin getInst] getName]/$port}
        }
        foreach pin [$net getBTerms] {
            if {[$pin getIoType] eq "INPUT"} {set source [$pin getName]}
        }
        if {$source ne $driver} {error "Different driver $source on $name"}
        dict set targets $name $count
    }
    set frozen {}
    foreach net [$block getNets] {
        if {![dict exists $targets [$net getName]] && ![$net isDoNotTouch]} {
            lappend frozen $net
            $net setDoNotTouch true
        }
    }
    puts "Selected data drivers $targets"
    estimate_parasitics -placement
    global_route -start_incremental
    repair_design -verbose -max_wire_length 0 -slew_margin 0 -cap_margin 0
    foreach net $frozen {$net setDoNotTouch false}
    # After fanout repair these added diodes are on the input side.
    # Keep each next to its new load to avoid long round trips across RAM.
    foreach {name driver load net} {
        ANTENNA_321 fanout630 fanout3973 net630
        ANTENNA_322 fanout906 fanout3974 net906
        ANTENNA_360 hold3753 fanout3976 net3752
    } {
        set diode [$block findInst $name]
        set src [$block findInst $driver]
        set buf [$block findInst $load]
        set data [$block findNet $net]
        if {![dict exists $targets $net] || [$data getSigType] ne "SIGNAL" ||
            [[$diode getMaster] getName] ne "sg13cmos5l_antennanp" ||
            [[$buf getMaster] getName] ne "sg13cmos5l_buf_1" ||
            [[$diode findITerm A] getNet] ne $data ||
            [[$src findITerm X] getNet] ne $data ||
            [[$buf findITerm A] getNet] ne $data ||
            [lsearch -exact $locked $buf] != -1} {error "Unexpected data net $net"}
        $diode setPlacementStatus PLACED
        $diode setLocation {*}[$src getLocation]
        $buf setLocation {*}[$src getLocation]
    }
    # Keep protection close to the D pin on the same side as the M2 trunk.
    set diode [$block findInst ANTENNA_324]
    set endpoint [$block findInst _23954_]
    set wire [[$endpoint findITerm D] getNet]
    if {![dict exists $targets net1340] || [$wire getSigType] ne "SIGNAL" || [[$diode findITerm A] getNet] ne $wire} {error "Unexpected D path"}
    lassign [$endpoint getLocation] x y
    $diode setPlacementStatus PLACED
    $diode setLocation [expr {$x + 12*$scale}] $y
    # Shorten the first loader input segment from the north pad.
    set buf [$block findInst fanout3981]
    if {![dict exists $targets {ui_in[5]}] || [[$buf getMaster] getName] ne "sg13cmos5l_buf_1" ||
        [[[$buf findITerm A] getNet] getName] ne {ui_in[5]} || [lsearch -exact $locked $buf]!=-1} {error "Unexpected loader input"}
    lassign [[$block findBTerm {ui_in[5]}] getFirstPinLocation] valid x y
    puts "Loader data pin $valid $x $y"
    if {$valid} {$buf setLocation $x [expr {$y - 30*$scale}]}
} elseif {$::env(OPERATION) eq "capture"} {
    global_route -start_incremental
    # Maintain hold margin on the two measured capture-data paths. Limit
    # changes to first-stage NAND inputs on cap_en and wr_ptr[1].
    foreach {sink pin launch} $::env(TARGETS) {
        set cell [$block findInst $sink]
        set driver [$block findInst $launch]
        set data [[$driver findITerm Q] getNet]
        if {[$data getSigType] ne "SIGNAL" ||
            ![string match sg13cmos5l_nand2* [[$cell getMaster] getName]] ||
            [[[$cell findITerm $pin] getNet] getName] ne [$data getName]} {
            error "Unexpected capture data path"
        }
        puts "Hold adjustment on [$data getName] to $sink/$pin"
        lassign [$cell getLocation] x y
        set loc [list [expr {1.0*$x/$scale}] [expr {1.0*$y/$scale}]]
        insert_buffer -buffer_cell sg13cmos5l_dlygate4sd3_1 -load_pins [list $sink/$pin] -location $loc -buffer_name capture_hold -net_name capture_data
    }
} else {
    error "Unknown operation"
}
detailed_placement
foreach inst $locked {$inst setPlacementStatus PLACED}
check_placement -verbose
global_route -end_incremental -allow_congestion -congestion_iterations 100
write_views
