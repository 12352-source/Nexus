#!/usr/bin/env perl
# Sample Perl automation script for NexusOrchestrator
use strict;
use warnings;
use POSIX qw(strftime);

my $task_name = $ARGV[0] // 'DefaultPerlTask';
my $env_name  = $ENV{'APP_ENVIRONMENT'} // $ARGV[1] // 'Development';
my $cust_code = $ENV{'CUSTOMER_CODE'} // 'GENERIC';
my $timestamp = strftime("%Y-%m-%dT%H:%M:%SZ", gmtime());

print "==================================================\n";
print " NexusOrchestrator -- Perl Script Execution\n";
print " Task Name   : $task_name\n";
print " Environment : $env_name\n";
print " Client Code : $cust_code\n";
print " Perl Ver    : $^V\n";
print " Timestamp   : $timestamp\n";
print "==================================================\n";

print "[OK] Perl job completed successfully.\n";
exit 0;
