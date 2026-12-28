# synthetic
create_clock -period 5.000 -name sys_clk [get_ports sys_clk]
set_property PACKAGE_PIN F12 [get_ports sys_clk]
set_property IOSTANDARD LVCMOS33 [get_ports sys_clk]
set_property -dict {PACKAGE_PIN AC13 IOSTANDARD LVCMOS18} [get_ports led]
set_property PACKAGE_PIN AA12 [get_ports adc_dco_p]
set_property IOSTANDARD LVDS [get_ports adc_dco_p]
