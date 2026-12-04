# Synthetic upstream capability probe. No external PDK is required.
set here [file dirname [info script]]
set out "/tmp/openroad-pdn"
if {[info exists ::env(STOCK_PDN_OUT)]} { set out $::env(STOCK_PDN_OUT) }
file mkdir $out
set recipe stock
if {[info exists ::env(STOCK_PDN_RECIPE)]} { set recipe $::env(STOCK_PDN_RECIPE) }
set aligned [expr {$recipe ne "stock"}]
set macro [expr {$recipe eq "macro-grid"}]
# The macro fixture widens each IP and pin along M9 to allow two
# physically spaced M10 straps across each IP.
if {$macro} {
  set input [open [file join $here chip.lef] r]
  set lef [string map {"SIZE 2 BY 12" "SIZE 5 BY 12" "2 3.6" "5 3.6" "2 9.6" "5 9.6"} [read $input]]
  close $input
  # The top horizontal trunks cross the macro on a separate upper metal.
  set extra {
LAYER V10
  TYPE CUT ;
  SPACING 0.88 ;
  RESISTANCE 0.5 ;
END V10
LAYER M11
  TYPE ROUTING ;
  DIRECTION HORIZONTAL ;
  PITCH 6 ;
  WIDTH 1.2 ;
  SPACING 0.8 ;
  RESISTANCE RPERSQ 0.03 ;
END M11
VIA P10 DEFAULT
  LAYER M10 ;
    RECT -0.6 -0.6 0.6 0.6 ;
  LAYER V10 ;
    RECT -0.4 -0.4 0.4 0.4 ;
  LAYER M11 ;
    RECT -0.6 -0.6 0.6 0.6 ;
END P10
}
  set lef [string map [list "VIA P9 DEFAULT" "${extra}VIA P9 DEFAULT"] $lef]
  set generated [open [file join $out macro.lef] w]
  puts -nonewline $generated $lef
  close $generated
  read_lef [file join $out macro.lef]
} else {
  read_lef [file join $here chip.lef]
}
read_def [file join $here chip.def]
read_liberty [file join $here chip.lib]
add_global_connection -net VDD -pin_pattern {^VP$} -power
add_global_connection -net VSS -pin_pattern {^VG$} -ground
global_connect
set_voltage_domain -power VDD -ground VSS
set polarity {}
if {$aligned} { set polarity {-starts_with POWER} }
if {$macro} {
  define_pdn_grid -name top -pins {M10 M11} {*}$polarity
  # Cross each macro's vertical access straps on M11, away from the pin rows.
  # Keep the global M10 trunks outside the macro access tracks.
  add_pdn_stripe -grid top -layer M11 -width 1.2 -spacing 4.8 -pitch 12 -offset 4 -starts_with POWER
  add_pdn_stripe -grid top -layer M10 -width 1.2 -spacing 0.8 -pitch 12 -offset 2 -starts_with POWER
  define_pdn_grid -macro -name ip_access -cells {IP} -grid_over_boundary -halo {0 0 0 0} -starts_with POWER
  add_pdn_stripe -grid ip_access -layer M10 -width 1.2 -spacing 0.8 -pitch 12 -offset 1 -starts_with POWER
  add_pdn_connect -grid ip_access -layers {M9 M10} -fixed_vias {P9}
  add_pdn_connect -grid ip_access -layers {M10 M11} -fixed_vias {P10}
  add_pdn_connect -grid top -layers {M10 M11} -fixed_vias {P10}
} else {
  define_pdn_grid -name top -pins {M9 M10} {*}$polarity
  add_pdn_stripe -grid top -layer M9 -width 1.2 -spacing 4.8 -pitch 12 -offset 2 {*}$polarity
  add_pdn_stripe -grid top -layer M10 -width 1.2 -spacing 4.8 -pitch 12 -offset 2 {*}$polarity
  add_pdn_connect -grid top -layers {M9 M10} -fixed_vias {P9}
}
if {$macro} {
  # Keep the generated structural evidence even when a branch is dangling.
  if {[catch {pdngen -skip_trim -failed_via_report [file join $out failed-vias.rpt]} why]} {
    if {$why ne "PDN-0233"} { error $why }
    puts "PDNGEN_MACRO_REJECTED $why"
    exit
  }
} else {
  pdngen
}
write_def [file join $out layout.def]
set block [ord::get_db_block]
foreach net_name {VDD VSS} {
  set count 0
  set net [$block findNet $net_name]
  foreach swire [$net getSWires] { incr count [llength [$swire getWires]] }
  if {$count == 0} { error "PDNGEN emitted no geometry for $net_name" }
  puts "PDNGEN_GEOMETRY $net_name $count"
  if {[catch {check_power_grid -net $net_name -dont_require_terminals} why]} {
    puts "PSM_CONNECTIVITY_REJECTED $net_name $why"
  } else {
    puts "PSM_CONNECTIVITY_EXECUTED $net_name"
  }
}
set_pdnsim_net_voltage -net VDD -voltage 1.0
set_pdnsim_net_voltage -net VSS -voltage 0.0
set_pdnsim_inst_power -inst afe -power 0.00058
set_pdnsim_inst_power -inst filter -power 0.00090
foreach net {VDD VSS} {
  set source {-source_type FULL}
  if {$aligned} { set source [list -vsrc [file join $here ${net}.loc]] }
  if {$macro} {
    set loc [file join $out ${net}.loc]
    set file [open $loc w]
    puts $file [expr {$net eq "VDD" ? "3,5,0.4,1.0" : "5,11,0.4,0.0"}]
    close $file
    set source [list -vsrc $loc]
  }
  if {[catch {analyze_power_grid -net $net {*}$source -enable_em -voltage_file [file join $out ${net}-voltage.csv] -em_outfile [file join $out ${net}-current.csv]} why]} {
    puts "PSM_ANALYSIS_REJECTED $net $why"
  } else {
    puts "PSM_ANALYSIS_EXECUTED $net"
    write_pg_spice -net $net {*}$source [file join $out ${net}.spice]
  }
}
